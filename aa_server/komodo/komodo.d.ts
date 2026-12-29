interface KomodoActionUpdate {
    _id?: { $oid: string };
    status: "Queued" | "InProgress" | "Complete";
    success: boolean;
    logs: { stdout: string; stderr: string; success: boolean }[];
}

declare const komodo: {
    execute(operation: "RunStackService", params: {
        stack: string;
        service: string;
        command: string[];
        no_tty: boolean;
        no_deps: boolean;
        pull: boolean;
    }): Promise<KomodoActionUpdate>;
    read(operation: "GetUpdate", params: { id: string }): Promise<KomodoActionUpdate>;
};
