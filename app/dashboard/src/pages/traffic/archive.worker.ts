/// <reference lib="webworker" />

import { ConnectionArchive, PAGE_SIZE } from "./records";
import type { Connection, ConnectionRow, DatasetSummary, Filters } from "./records";
import { writeTrafficWorkbook } from "./workbook";
import type { WorkbookText } from "./workbook";

export type ArchiveInput = { name: string; file: File } | { name: string; url: string; token: string };

export type WorkerCommands = {
  load: { sources: ArchiveInput[] };
  query: { filters: Filters; page: number };
  detail: { key: string };
  export: { filters: Filters; labels: WorkbookText };
  clear: Record<string, never>;
};

export type WorkerResults = {
  load: { summary: DatasetSummary; malformed: number; failed: string[] };
  query: { rows: ConnectionRow[]; total: number; page: number };
  detail: Connection | undefined;
  export: Blob;
  clear: undefined;
};

type Request = { [K in keyof WorkerCommands]: { id: number; type: K; data: WorkerCommands[K] } }[keyof WorkerCommands];
const scope = self as unknown as DedicatedWorkerGlobalScope;
let archive = new ConnectionArchive();

async function sourceStream(source: ArchiveInput) {
  if ("file" in source) return source.file.stream();
  const response = await fetch(source.url, {
    headers: { Authorization: `Bearer ${source.token}` },
    cache: "no-store",
  });
  if (!response.ok || !response.body) throw new Error("Could not read archive");
  return response.body;
}

async function importSource(stream: ReadableStream<Uint8Array>, target: ConnectionArchive) {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let malformed = 0;
  let rest = "";
  let discarding = false;
  function ingest(text: string) {
    const lines = (rest + text).split("\n");
    rest = lines.pop() || "";
    for (const line of lines) {
      if (discarding) {
        discarding = false;
      } else if (line.trim() && !target.add(line)) {
        malformed += 1;
      }
    }
    if (rest.length > 65536) {
      if (!discarding) malformed += 1;
      discarding = true;
      rest = "";
    }
  }
  try {
    while (true) {
      const chunk = await reader.read();
      if (chunk.done) break;
      ingest(decoder.decode(chunk.value, { stream: true }));
    }
    ingest(decoder.decode() + "\n");
    return malformed;
  } finally {
    await reader.cancel();
    reader.releaseLock();
  }
}

async function run({ type, data }: Request) {
  switch (type) {
    case "load": {
      const current = archive;
      let malformed = 0;
      const failed: string[] = [];
      for (const source of data.sources) {
        try {
          malformed += await importSource(await sourceStream(source), current);
        } catch {
          failed.push(source.name);
        }
      }
      return { summary: current.update(), malformed, failed };
    }
    case "query": {
      const rows = archive.select(data.filters);
      const page = Math.min(data.page, Math.max(0, Math.ceil(rows.length / PAGE_SIZE) - 1));
      return {
        rows: rows.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE).map(({ events, ...row }) => row),
        total: rows.length, page,
      };
    }
    case "detail":
      return archive.detail(data.key);
    case "export":
      return writeTrafficWorkbook(archive.select(data.filters), data.labels);
    case "clear":
      archive = new ConnectionArchive();
      return;
  }
}

scope.onmessage = async ({ data }: MessageEvent<Request>) => {
  try {
    scope.postMessage({ id: data.id, result: await run(data) });
  } catch {
    scope.postMessage({ id: data.id, error: true });
  }
};
