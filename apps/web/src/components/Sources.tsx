import type { Source } from "@/lib/api";

// The files the agent read for an answer, each linking to those lines on
// GitHub. Built by the API from the tools it ran, so every one was really read.
// Labelled "read", not "sources": reading a file doesn't prove the answer.
export default function Sources({ sources }: { sources: Source[] }) {
  if (sources.length === 0) return null;
  return (
    <div className="mt-2 border-t border-zinc-300 pt-2 text-sm dark:border-zinc-700">
      <p className="font-medium text-zinc-600 dark:text-zinc-400">
        Files the agent read
      </p>
      <ul className="flex flex-col gap-0.5">
        {sources.map((source) => (
          <li key={source.url}>
            <a
              href={source.url}
              target="_blank"
              rel="noopener noreferrer"
              className="text-blue-600 underline break-all dark:text-blue-400"
            >
              📄 {source.repo} › {source.path}
            </a>{" "}
            <span className="text-zinc-500">
              (lines {source.start_line}–{source.end_line})
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}
