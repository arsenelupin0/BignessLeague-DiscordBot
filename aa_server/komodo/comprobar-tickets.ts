// Komodo Action. Consulta los hilos activos usando la identidad del bot.
// Core ejecuta este código dentro de su función asíncrona. tsconfig.json configura el análisis local.
const ticketCheck = `
import http.client
import json

from bigness_league_bot.core.settings import Settings
from bigness_league_bot.infrastructure.discord.tickets import TicketStateStore

settings = Settings.from_deploy()
tickets = TicketStateStore(settings.ticket_state_file).active_records()
print(f"Tickets activos en el almacén: {len(tickets)}")

for ticket in tickets:
    connection = http.client.HTTPSConnection("discord.com", timeout=8)
    try:
        connection.request("GET", f"/api/v10/channels/{ticket.thread_id}", headers={
            "Authorization": f"Bot {settings.token}",
            "User-Agent": "Bigness League Discord Bot",
        })
        response = connection.getresponse()
        if response.status != 200:
            raise SystemExit(f"Ticket #{ticket.ticket_number}: Discord respondió HTTP {response.status}.")
        channel = json.load(response)
    finally:
        connection.close()

    if str(channel["id"]) != str(ticket.thread_id) or str(channel["parent_id"]) != str(ticket.forum_channel_id):
        raise SystemExit(f"Ticket #{ticket.ticket_number}: Discord no devolvió el hilo y foro guardados.")
    if channel["type"] != 11:
        raise SystemExit(f"Ticket #{ticket.ticket_number}: el canal de Discord no es un hilo público de foro.")

    metadata = channel["thread_metadata"]
    archived = "sí" if metadata["archived"] else "no"
    locked = "sí" if metadata["locked"] else "no"
    print(f"Ticket #{ticket.ticket_number}: activo, hilo y foro confirmados por Discord (HTTP 200), archivado {archived}, bloqueado {locked}.")
`;

let update = await komodo.execute("RunStackService", {
    stack: "bigness-league-bot",
    service: "bot",
    command: ["python", "-c", ticketCheck],
    no_tty: true,
    no_deps: true,
    pull: false,
});

const updateId = update._id?.$oid;
const deadline = Date.now() + 60_000;
while (update.status !== "Complete" && updateId && Date.now() < deadline) {
    await new Promise((resolve) => setTimeout(resolve, 1_000));
    update = await komodo.read("GetUpdate", {id: updateId});
}
if (update.status !== "Complete") {
    throw new Error("La consulta sigue pendiente. Revisa Run Stack Service en Updates del Stack.");
}

for (const log of update.logs) {
    for (const line of log.stdout.split("\n")) {
        if (/^(Tickets activos|Ticket #)/.test(line.trim())) console.log(line.trim());
    }
    if (!log.success && log.stderr.trim()) console.error(log.stderr.trim());
}
if (!update.success) throw new Error("No se pudo confirmar el estado de los tickets en Discord.");
