const assert = require("node:assert/strict");
const {readFileSync} = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const {runInNewContext} = require("node:vm");

const action = readFileSync(path.join(__dirname, "..", "release.js"), "utf8");
const revision = "a".repeat(40);
const previous = "b".repeat(40);
const event = {
    WEBHOOK_BRANCH: "master",
    WEBHOOK_BODY: {kind: "ci_deploy", ref: "refs/heads/master", project_id: "3", pipeline_id: "12", sha: revision},
};

function fixture({
                     production = true, args = production ? event : {}, old = previous, healthy = true,
                     fail = false, change = false, busy = false, overrides = {}, digest = false,
                     firstInspection = {}
                 } = {}) {
    const branch = production ? "master" : "develop";
    const profile = production ? "production" : "development";
    const name = production ? "bigness-league-bot" : "bigness-league-bot-dev";
    const config = {
        server_id: "server", project_name: name, files_on_host: true, run_build: true, auto_pull: false,
        run_directory: "/etc/blbot/stacks/" + profile,
        file_paths: ["compose.release.yaml", "compose." + profile + ".yaml"], env_file_path: "revision.env",
        environment: old ? "BLBOT_REVISION=" + old + "\n" : "",
        ...overrides,
    };
    const commands = [];
    const writes = [];
    const deployments = [];
    const dockerId = "sha256:" + "d".repeat(64);
    const runningImage = () => "bigness-league-discord-bot:" + profile + "-" + running;
    let running = old;
    const komodo = {
        async execute_server_terminal({command}, cb) {
            assert.ok(command.includes("runuser -u bl-user -- /usr/local/libexec/blbot/prepare_release.py "));
            assert.ok(command.includes(" " + branch));
            commands.push(command);
            const moved = change && commands.length === 3;
            cb.onLine("BLBOT_CANDIDATE=" + (moved ? "none" : revision));
            cb.onFinish(0);
        },
        async read(op, params) {
            if (op === "GetServer") return {_id: {$oid: "server"}};
            assert.equal(params.stack, name);
            if (op === "GetStack") return {name, config: {...config}, _id: {$oid: "stack"}};
            if (op === "GetStackActionState") return {deploying: busy && deployments.length > 0};
            if (op === "InspectStackContainer") {
                assert.equal(params.service, "bot");
                assert.ok(digest);
                return {
                    Id: "container", Image: dockerId,
                    Config: {Image: runningImage(), Labels: {"org.opencontainers.image.revision": running}},
                    State: {Status: "running", Health: {Status: "healthy"}},
                    ...(!deployments.length ? firstInspection : {}),
                };
            }
            if (op !== "ListStackServices") assert.fail(op);
            return [{
                service: "bot", state: healthy || deployments.length ? "Running" : "Exited",
                container: {id: "container", image: digest ? dockerId : runningImage(), health: "healthy"}
            }];
        },
        async write(op, params) {
            assert.equal(op, "UpdateStack");
            assert.equal(params.id, "stack");
            assert.deepEqual(Object.keys(params.config), ["environment"]);
            config.environment = params.config.environment;
            writes.push(config.environment.trim().split("=")[1]);
        },
        async execute(op, params) {
            assert.equal(op, "DeployStack");
            assert.equal(params.stack, name);
            assert.equal(params.destroy_before_deploy, false);
            running = writes.at(-1);
            deployments.push(running);
            return {status: "Complete", success: !(fail && running === revision), _id: {$oid: "update"}};
        },
    };
    const source = action.replace('const branch = "develop";', 'const branch = "' + branch + '";');
    const run = () => runInNewContext("(async () => {" + source + "})()", {
        komodo, ARGS: args, setTimeout, clearTimeout, console: {
            log() {
            }
        },
    }, {timeout: 2000});
    return {run, writes, deployments, commands};
}

test("master waits for the notifying push and deploys a single verified revision", async () => {
    const f = fixture();
    await f.run();
    assert.ok(f.commands[0].endsWith("wait master " + revision + " 12"));
    assert.ok(f.commands[2].endsWith("candidate master " + revision + " 12"));
    assert.deepEqual(f.deployments, [revision]);
});

test("develop rejects webhooks and starts only with a manual Action", async () => {
    const rejected = fixture({production: false, args: event});
    await assert.rejects(rejected.run());
    assert.deepEqual(rejected.commands, []);
    const manual = fixture({production: false, old: revision, healthy: false});
    await manual.run();
    assert.ok(manual.commands[0].endsWith("candidate develop"));
    assert.deepEqual(manual.deployments, [revision]);
});

test("malformed events never reach a terminal", async () => {
    for (const change of [{project_id: "1"}, {sha: revision + " "}, {pipeline_id: "0"}, {ref: "refs/heads/develop"}]) {
        const f = fixture({args: {...event, WEBHOOK_BODY: {...event.WEBHOOK_BODY, ...change}}});
        await assert.rejects(f.run());
        assert.deepEqual(f.commands, []);
    }
});

test("wrong Stack settings or a new HEAD prevent all writes", async () => {
    for (const settings of [{change: true}, {overrides: {webhook_enabled: true}}, {overrides: {auto_pull: true}},
        {overrides: {project_name: "other"}}, {overrides: {file_paths: ["compose.git.yaml"]}},
        {overrides: {environment: "OTHER=1"}}]) {
        const f = fixture(settings);
        await assert.rejects(f.run());
        assert.deepEqual(f.writes, []);
    }
});

test("redelivery is idempotent and a failure restores only a previously healthy release", async () => {
    const same = fixture({old: revision});
    await same.run();
    assert.deepEqual(same.writes, []);
    const f = fixture({fail: true});
    await assert.rejects(f.run());
    assert.deepEqual(f.deployments, [revision, previous]);
    for (const options of [{busy: true}, {healthy: false}, {old: null}]) {
        const initial = fixture({...options, fail: true});
        await assert.rejects(initial.run());
        assert.deepEqual(initial.deployments, [revision]);
    }
});

test("a Docker ID requires inspecting the same healthy container, image tag and revision", async () => {
    const same = fixture({old: revision, digest: true});
    await same.run();
    assert.deepEqual(same.writes, []);
    for (const firstInspection of [
        {Id: "another-container"}, {Image: "sha256:" + "e".repeat(64)},
        {Config: {Image: "other", Labels: {"org.opencontainers.image.revision": revision}}},
        {
            Config: {
                Image: "bigness-league-discord-bot:production-" + revision,
                Labels: {"org.opencontainers.image.revision": previous}
            }
        },
        {State: {Status: "running", Health: {Status: "unhealthy"}}},
    ]) {
        const f = fixture({old: revision, digest: true, firstInspection});
        await f.run();
        assert.deepEqual(f.deployments, [revision]);
    }
    const rollback = fixture({digest: true, fail: true});
    await assert.rejects(rollback.run());
    assert.deepEqual(rollback.deployments, [revision, previous]);
});
