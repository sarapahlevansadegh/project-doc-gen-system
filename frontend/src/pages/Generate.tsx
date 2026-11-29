import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { devicesApi, documentsApi } from "@/services/api";
import type { OutputJob, OutputJobStatus, OutputKey } from "@/services/api";

interface OutputOption {
  key: OutputKey;
  label: string;
  description: string;
  available: boolean;
}

// SRS is the only output that is generated today. SAD and SDLC can be selected
// so the full flow is visible, but they report "in development" and produce
// no content.
const OUTPUTS: OutputOption[] = [
  {
    key: "srs",
    label: "SRS",
    description: "Software Requirements Specification",
    available: true,
  },
  {
    key: "sad",
    label: "SAD",
    description: "Software Architectural Design",
    available: false,
  },
  {
    key: "sdlc",
    label: "SDLC",
    description: "Software Development Life Cycle",
    available: false,
  },
];

const INPUT_TYPE_LABELS: Record<string, string> = {
  concept: "Concept",
  gui_input: "GUI input",
  driver_input: "Driver input",
  hardware_design: "Hardware design",
  other: "Other",
};

const POLL_INTERVAL_MS = 2000;

function errorMessage(err: unknown, fallback: string): string {
  const detail = (err as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  if (typeof detail === "string") return detail;
  return err instanceof Error ? err.message : fallback;
}

function StatusBadge({ status }: { status: string }) {
  const styles: Record<string, string> = {
    pending: "bg-gray-100 text-gray-700",
    processing: "bg-blue-50 text-blue-700",
    completed: "bg-green-50 text-green-700",
    failed: "bg-red-50 text-red-700",
    not_implemented: "bg-yellow-50 text-yellow-700",
  };
  const labels: Record<string, string> = {
    not_implemented: "In development",
  };
  return (
    <span
      className={`inline-flex items-center rounded-full px-2 py-1 text-xs font-medium ${
        styles[status] ?? "bg-gray-100 text-gray-700"
      }`}
    >
      {labels[status] ?? status}
    </span>
  );
}

function OutputCard({ job }: { job: OutputJob }) {
  const option = OUTPUTS.find((o) => o.key === job.output_type);
  const [status, setStatus] = useState<OutputJobStatus | null>(null);
  const [downloadError, setDownloadError] = useState<string | null>(null);

  useEffect(() => {
    if (job.status === "not_implemented") return;

    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    const poll = async () => {
      try {
        const data = await documentsApi.outputStatus(job.job_id);
        if (cancelled) return;
        setStatus(data);
        if (data.status === "completed" || data.status === "failed") return;
      } catch {
        if (cancelled) return;
      }
      timer = setTimeout(poll, POLL_INTERVAL_MS);
    };

    poll();
    return () => {
      cancelled = true;
      if (timer) clearTimeout(timer);
    };
  }, [job.job_id, job.status]);

  const current = status?.status ?? job.status;
  const summary = status?.summary;

  const download = async () => {
    setDownloadError(null);
    try {
      const blob = await documentsApi.download(job.job_id);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${job.output_type.toUpperCase()}-draft.docx`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setDownloadError(errorMessage(err, "Download failed"));
    }
  };

  return (
    <div className="rounded-lg border border-gray-200 bg-white p-5 shadow-sm">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h3 className="text-base font-semibold text-gray-900">
            {option?.label ?? job.output_type.toUpperCase()}
          </h3>
          <p className="text-sm text-gray-500">{option?.description}</p>
        </div>
        <StatusBadge status={current} />
      </div>

      {current === "not_implemented" && (
        <p className="mt-3 text-sm text-gray-600">
          This output is in development. Nothing is generated for it yet.
        </p>
      )}

      {(current === "pending" || current === "processing") && (
        <div className="mt-4 space-y-2">
          <div className="h-2 w-full overflow-hidden rounded-full bg-gray-100">
            <div
              className="h-2 rounded-full bg-blue-500 transition-all"
              style={{ width: `${status?.progress ?? 0}%` }}
            />
          </div>
          <p className="text-xs text-gray-500">
            {status?.current_section
              ? `Section ${status.current_section} (${status.progress}%)`
              : "Waiting to start..."}
          </p>
        </div>
      )}

      {current === "failed" && (
        <p className="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-800">
          {status?.error_message ?? "Generation failed."}
        </p>
      )}

      {current === "completed" && (
        <div className="mt-4 space-y-3">
          {summary && (
            <ul className="space-y-1 text-sm text-gray-700">
              <li>{summary.sections} sections generated</li>
              <li>{summary.statements} statements</li>
              <li>{summary.needs_review} items waiting for engineer review</li>
              <li>{summary.sections_needing_input} sections need engineer input</li>
            </ul>
          )}
          <p className="text-xs text-gray-500">
            Draft only. Every item must be reviewed by an engineer before approval.
          </p>
          <button
            type="button"
            onClick={download}
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700"
          >
            Download Word file
          </button>
          {downloadError && <p className="text-sm text-red-600">{downloadError}</p>}
        </div>
      )}
    </div>
  );
}

export default function Generate() {
  const [deviceId, setDeviceId] = useState("");
  const [selected, setSelected] = useState<Record<OutputKey, boolean>>({
    srs: true,
    sad: false,
    sdlc: false,
  });
  const [jobs, setJobs] = useState<OutputJob[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const { data: devicesResponse, isLoading: devicesLoading } = useQuery({
    queryKey: ["devices", "all"],
    queryFn: () => devicesApi.list({ limit: 200 }),
  });
  const devices = devicesResponse?.items ?? [];
  const selectedDevice = devices.find((d) => d.id === deviceId);

  const typedDocuments = (selectedDevice?.documents ?? []).filter((d) => d.input_type);
  const inputCounts = typedDocuments.reduce<Record<string, number>>((acc, doc) => {
    const type = doc.input_type as string;
    acc[type] = (acc[type] ?? 0) + 1;
    return acc;
  }, {});

  const chosen = OUTPUTS.filter((o) => selected[o.key]).map((o) => o.key);

  const generateMutation = useMutation({
    mutationFn: documentsApi.generateOutputs,
    onSuccess: (data) => {
      setJobs(data.jobs);
      setError(null);
    },
    onError: (err: unknown) => {
      setError(errorMessage(err, "Generation failed"));
    },
  });

  const canStart =
    deviceId !== "" &&
    typedDocuments.length > 0 &&
    chosen.length > 0 &&
    !generateMutation.isPending &&
    jobs === null;

  const start = () => {
    setError(null);
    generateMutation.mutate({ device_id: deviceId, outputs: chosen });
  };

  const reset = () => {
    setJobs(null);
    setError(null);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-gray-900">Generate</h1>
        <p className="mt-1 text-sm text-gray-500">
          Choose a device and the outputs you need. They are generated one after another from the
          device input files.
        </p>
      </div>

      <div className="space-y-4 rounded-lg border border-gray-200 bg-white p-6 shadow-sm">
        <div>
          <label htmlFor="device" className="block text-sm font-medium text-gray-700">
            Device
          </label>
          <select
            id="device"
            value={deviceId}
            disabled={jobs !== null}
            onChange={(e) => setDeviceId(e.target.value)}
            className="mt-1 block w-full rounded-md border border-gray-300 px-3 py-2 text-sm"
          >
            <option value="">{devicesLoading ? "Loading devices..." : "Select a device"}</option>
            {devices.map((device) => (
              <option key={device.id} value={device.id}>
                {device.name}
                {device.model ? ` (${device.model})` : ""}
              </option>
            ))}
          </select>
        </div>

        {selectedDevice && (
          <div className="text-sm text-gray-700">
            <p className="font-medium">Input files</p>
            {typedDocuments.length === 0 ? (
              <p className="mt-1 text-red-600">
                This device has no typed input files. Upload them on the Devices page first.
              </p>
            ) : (
              <ul className="mt-1 flex flex-wrap gap-2">
                {Object.entries(inputCounts).map(([type, count]) => (
                  <li key={type} className="rounded-full bg-gray-100 px-3 py-1 text-xs text-gray-700">
                    {INPUT_TYPE_LABELS[type] ?? type} x {count}
                  </li>
                ))}
              </ul>
            )}
          </div>
        )}

        <div>
          <p className="text-sm font-medium text-gray-700">Outputs</p>
          <div className="mt-2 space-y-2">
            {OUTPUTS.map((option) => (
              <label
                key={option.key}
                className="flex cursor-pointer items-start gap-3 rounded-md border border-gray-200 p-3"
              >
                <input
                  type="checkbox"
                  checked={selected[option.key]}
                  disabled={jobs !== null}
                  onChange={(e) =>
                    setSelected((prev) => ({ ...prev, [option.key]: e.target.checked }))
                  }
                  className="mt-1"
                />
                <span className="text-sm">
                  <span className="font-medium text-gray-900">{option.label}</span>
                  <span className="text-gray-600"> - {option.description}</span>
                  {!option.available && (
                    <span className="ml-2 rounded-full bg-yellow-50 px-2 py-0.5 text-xs text-yellow-700">
                      In development
                    </span>
                  )}
                </span>
              </label>
            ))}
          </div>
        </div>

        {error && <p className="rounded-md bg-red-50 p-3 text-sm text-red-800">{error}</p>}

        <div className="flex items-center gap-3">
          <button
            type="button"
            onClick={start}
            disabled={!canStart}
            className="rounded-md bg-blue-600 px-4 py-2 text-sm font-medium text-white hover:bg-blue-700 disabled:cursor-not-allowed disabled:bg-gray-300"
          >
            {generateMutation.isPending ? "Starting..." : "Generate selected outputs"}
          </button>
          {jobs !== null && (
            <button
              type="button"
              onClick={reset}
              className="rounded-md border border-gray-300 px-4 py-2 text-sm font-medium text-gray-700 hover:bg-gray-50"
            >
              New generation
            </button>
          )}
        </div>
      </div>

      {jobs !== null && (
        <div className="space-y-4">
          {jobs.map((job) => (
            <OutputCard key={job.job_id} job={job} />
          ))}
        </div>
      )}
    </div>
  );
}
