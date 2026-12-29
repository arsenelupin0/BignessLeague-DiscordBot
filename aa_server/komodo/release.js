// Instalar dos Actions independientes. Solo la de master admite el listener de GitLab.
const branch = "develop";
const production = branch === "master";
const profile = production ? "production" : "development";
const stackName = production ? "bigness-league-bot" : "bigness-league-bot-dev";
const server = "pkserver";
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const isSha = (s) => typeof s === "string" && /^[0-9a-f]{40}$/.test(s);
const isId = (s) => typeof s === "string" && /^[1-9][0-9]{0,17}$/.test(s);
const image = (sha) => `bigness-league-discord-bot:${profile}-${sha}`;
const environment = (sha) => `BLBOT_REVISION=${sha}\n`;

async function host(verb, sha, pipeline) {
    const seconds = {candidate: 60, wait: 120, prepare: 300}[verb];
    if (!seconds || (sha !== undefined && !isSha(sha)) ||
        (pipeline !== undefined && (!production || !isId(pipeline)))) {
        throw new Error("Argumentos de publicación no válidos.");
    }
    const args = [verb, branch, sha, pipeline].filter((value) => value !== undefined).join(" ");
    const results = [];
    let exit;
    let timer;
    try {
        await Promise.race([
            komodo.execute_server_terminal({
                server, terminal: `blbot-${profile}-release`,
                command: `timeout --kill-after=10s ${seconds}s /usr/sbin/runuser -u bl-user -- /usr/local/libexec/blbot/prepare_release.py ${args}`,
                init: {command: "bash"},
            }, {
                onLine: (line) => {
                    const match = /^BLBOT_CANDIDATE=([a-f0-9]{40}|none)$/.exec(line.trim());
                    if (match) results.push(match[1]);
                },
                onFinish: (code) => {
                    exit = String(code);
                },
            }),
            new Promise((_, reject) => {
                timer = setTimeout(() => reject(new Error("Tiempo de preparación agotado.")), (seconds + 20) * 1000);
            }),
        ]);
    } finally {
        clearTimeout(timer);
    }
    if (exit !== "0" || results.length !== 1) {
        throw new Error(`Error en ${verb} para ${branch} (salida ${exit ?? "desconocida"}). Revisa la terminal de Komodo.`);
    }
    return results[0];
}

async function target(serverId) {
    const stack = await komodo.read("GetStack", {stack: stackName});
    const config = stack.config;
    const paths = ["compose.release.yaml", `compose.${profile}.yaml`];
    if (stack.name !== stackName || config.project_name !== stackName || config.server_id !== serverId ||
        !config.files_on_host || config.linked_repo || config.swarm_id || !config.run_build || config.auto_pull ||
        config.run_directory !== `/etc/blbot/stacks/${profile}` || config.env_file_path !== "revision.env" ||
        JSON.stringify(config.file_paths) !== JSON.stringify(paths) || config.auto_update ||
        config.poll_for_updates || config.webhook_enabled || config.destroy_before_deploy || config.force_recreate ||
        (config.environment && !/^BLBOT_REVISION=[0-9a-f]{40}\n?$/.test(config.environment))) {
        throw new Error(`Revisa el Stack ${stackName} y los archivos del entorno ${profile}.`);
    }
    return stack;
}

async function service() {
    const entries = await komodo.read("ListStackServices", {stack: stackName});
    return entries.find((entry) => entry.service === "bot");
}

async function healthy(current, sha) {
    const container = current?.container;
    if (!isSha(sha) || current?.state !== "Running" || current.not_deployed ||
        container?.health !== "healthy") return false;
    const reported = container.image ?? current.image;
    if (reported === image(sha)) return true;
    // Docker can report an image ID instead of the tag. Never trust a desired tag alone.
    if (!/^sha256:[a-f0-9]{64}$/.test(reported) || !container.id) return false;
    const inspected = await komodo.read("InspectStackContainer", {stack: stackName, service: "bot"});
    return inspected.Id === container.id && inspected.Image === reported &&
        inspected.Config?.Image === image(sha) &&
        inspected.Config?.Labels?.["org.opencontainers.image.revision"] === sha &&
        inspected.State?.Status === "running" && inspected.State?.Health?.Status === "healthy";
}

async function busy() {
    return Object.values(await komodo.read("GetStackActionState", {stack: stackName})).includes(true);
}

async function deploy(sha) {
    const started = await komodo.execute("DeployStack", {
        stack: stackName, auto_pull: false, force_recreate: false, destroy_before_deploy: false,
    });
    const id = started._id.$oid;
    console.log(`Komodo ${id} · ${profile} · ${sha}`);
    const deadline = Date.now() + 300_000;
    let update = started;
    while (update.status !== "Complete" && Date.now() < deadline) {
        await sleep(4000);
        update = await komodo.read("GetUpdate", {id});
    }
    if (update.status !== "Complete" || !update.success) {
        throw new Error(`El despliegue ${id} no terminó correctamente.`);
    }
    const healthDeadline = Date.now() + 120_000;
    do {
        if (await healthy(await service(), sha)) return;
        await sleep(4000);
    } while (Date.now() < healthDeadline);
    throw new Error(`Discord no está listo en ${image(sha)}.`);
}

async function release() {
    if (!["master", "develop"].includes(branch)) throw new Error("Rama desconocida.");
    const args = typeof ARGS === "undefined" ? {} : ARGS;
    const webhook = "WEBHOOK_BODY" in args || "WEBHOOK_BRANCH" in args;
    const event = args.WEBHOOK_BODY;
    if (webhook && (!production || args.WEBHOOK_BRANCH !== "master" || event?.kind !== "ci_deploy" ||
        event.ref !== "refs/heads/master" || event.project_id !== "3" ||
        !isId(event.pipeline_id) || !isSha(event.sha))) {
        throw new Error("Aviso de despliegue rechazado.");
    }
    const pipeline = event?.pipeline_id;
    const sha = await host(webhook ? "wait" : "candidate", event?.sha, pipeline);
    if (!isSha(sha) || (webhook && sha !== event.sha)) {
        throw new Error(`No hay un commit validado y vigente en ${branch} para esta solicitud.`);
    }

    const serverId = (await komodo.read("GetServer", {server}))._id.$oid;
    await target(serverId);
    if (await host("prepare", sha, pipeline) !== sha) throw new Error("La rama cambió durante la preparación.");
    const deadline = Date.now() + 360_000;
    while (await busy()) {
        if (Date.now() > deadline) throw new Error("El Stack continúa ocupado.");
        await sleep(4000);
    }
    const stack = await target(serverId);
    const previous = stack.config.environment || "";
    const oldSha = previous.trim().split("=")[1];
    const previouslyHealthy = await healthy(await service(), oldSha);
    if (oldSha === sha && previouslyHealthy) {
        console.log(`${profile} ya está ejecutando ${sha}.`);
        return;
    }
    const setRevision = (value) => komodo.write("UpdateStack", {
        id: stack._id.$oid, config: {environment: value},
    });
    if (await host("candidate", sha, pipeline) !== sha || await busy() ||
        ((await target(serverId)).config.environment || "") !== previous) {
        throw new Error("La revisión o el Stack cambiaron antes de publicar.");
    }

    try {
        await setRevision(environment(sha));
        await deploy(sha);
        console.log(`Discord listo en ${profile} con ${sha}.`);
    } catch (error) {
        const latest = await target(serverId);
        if (latest.config.environment?.trim() === environment(sha).trim() && !(await busy())) {
            if (previouslyHealthy && oldSha !== sha) {
                console.log(`Recuperando la revisión sana anterior ${oldSha}.`);
                await setRevision(previous);
                await deploy(oldSha);
            } else {
                console.log("Sin revisión sana anterior gestionada. Revisa el Stack antes de reintentar.");
            }
        }
        throw error;
    }
}

await release();
