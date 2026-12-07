"use client";

import { AlertOctagon, ExternalLink, Flame } from "lucide-react";
import type { UrgentAdvisory } from "@/types/rag";

interface UrgentBannerProps {
  advisories: UrgentAdvisory[];
  onAdvisoryLinkClick?: (campaignId: string, sourceUrl: string | null) => void;
}

/**
 * High-contrast safety alert banner for deterministic ``DO_NOT_DRIVE`` and
 * ``PARK_OUTSIDE`` recall advisories.
 */
export function UrgentBanner({
  advisories,
  onAdvisoryLinkClick,
}: UrgentBannerProps) {
  if (!advisories || advisories.length === 0) {
    return null;
  }

  return (
    <div
      className="space-y-3"
      role="alert"
      aria-live="assertive"
      data-testid="urgent-advisory-banner"
    >
      {advisories.map((advisory) => {
        const isDoNotDrive = advisory.advisory_type === "DO_NOT_DRIVE";

        const containerClasses = isDoNotDrive
          ? "border-2 border-red-600 bg-red-50 text-red-950"
          : "border-2 border-amber-500 bg-amber-50 text-amber-950";

        const badgeClasses = isDoNotDrive
          ? "bg-red-600 text-white"
          : "bg-amber-600 text-white";

        const titleText = isDoNotDrive
          ? "DO NOT DRIVE ADVISORY"
          : "PARK OUTSIDE ADVISORY";

        return (
          <div
            key={`${advisory.advisory_type}-${advisory.campaign_id}`}
            className={`rounded-xl p-4 shadow-sm ${containerClasses}`}
          >
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div className="flex items-center gap-2.5">
                {isDoNotDrive ? (
                  <AlertOctagon className="h-5 w-5 shrink-0 text-red-600" />
                ) : (
                  <Flame className="h-5 w-5 shrink-0 text-amber-600" />
                )}
                <span
                  className={`inline-flex items-center rounded-md px-2.5 py-0.5 text-xs font-bold tracking-wide uppercase ${badgeClasses}`}
                >
                  {titleText}
                </span>
                <span className="font-mono text-xs font-semibold opacity-90">
                  Campaign {advisory.campaign_id}
                </span>
              </div>

              {advisory.source_url && (
                <a
                  href={advisory.source_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  onClick={() =>
                    onAdvisoryLinkClick?.(
                      advisory.campaign_id,
                      advisory.source_url,
                    )
                  }
                  className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-semibold underline-offset-2 hover:underline ${
                    isDoNotDrive
                      ? "bg-red-100 text-red-900"
                      : "bg-amber-100 text-amber-900"
                  }`}
                >
                  Official NHTSA Notice
                  <ExternalLink className="h-3.5 w-3.5" />
                </a>
              )}
            </div>

            {advisory.summary && (
              <p className="mt-2.5 text-sm font-medium leading-relaxed">
                {advisory.summary}
              </p>
            )}

            {advisory.remedy && (
              <p className="mt-1.5 text-xs leading-relaxed opacity-90">
                <span className="font-semibold">Official Remedy: </span>
                {advisory.remedy}
              </p>
            )}

            {advisory.vehicle_keys.length > 0 && (
              <div className="mt-2.5 flex flex-wrap gap-1.5">
                {advisory.vehicle_keys.slice(0, 6).map((vk) => (
                  <span
                    key={vk}
                    className={`rounded px-2 py-0.5 font-mono text-[11px] ${
                      isDoNotDrive
                        ? "bg-red-100/80 text-red-900"
                        : "bg-amber-100/80 text-amber-900"
                    }`}
                  >
                    {vk}
                  </span>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
