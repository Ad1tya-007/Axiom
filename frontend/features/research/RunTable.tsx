import { RunRow } from "@/features/research/RunRow";
import type { Run } from "@/lib/types";

export function RunTable({ runs }: { runs: Run[] }) {
  return (
    <div className="panel table-scroll">
      <table className="data">
        <caption className="sr-only">Research runs</caption>
        <thead>
          <tr>
            <th scope="col">Research question</th>
            <th scope="col">Status</th>
            <th scope="col">Model</th>
            <th scope="col">Cost</th>
            <th scope="col">Sources</th>
            <th scope="col">Duration</th>
            <th scope="col">Updated</th>
            <th scope="col">
              <span className="sr-only">Actions</span>
            </th>
          </tr>
        </thead>
        <tbody>
          {runs.map((run) => (
            <RunRow key={run.id} run={run} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
