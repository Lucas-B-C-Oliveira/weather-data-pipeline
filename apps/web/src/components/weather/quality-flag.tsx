import { TriangleAlertIcon } from "lucide-react";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { RankedReading } from "@/lib/api/client";

/**
 * Marks a reading the API flagged as suspect. The values stay visible; this says why to doubt them.
 */
export function QualityFlag({ quality }: { quality: RankedReading["quality"] }) {
  if (quality.status === "ok") return null;
  const reasons = quality.issues.join(" ");

  return (
    <Tooltip>
      <TooltipTrigger
        className="ml-2 inline-flex items-center gap-1 rounded text-xs font-normal text-status-partial focus-visible:outline-2"
        aria-label={`Suspect data: ${reasons}`}
      >
        <TriangleAlertIcon className="size-3.5" aria-hidden />
        Suspect
      </TooltipTrigger>
      <TooltipContent className="flex-col items-start">
        {quality.issues.map((issue) => (
          <span key={issue}>{issue}</span>
        ))}
      </TooltipContent>
    </Tooltip>
  );
}
