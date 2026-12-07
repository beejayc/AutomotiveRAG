import { NextRequest, NextResponse } from "next/server";

/**
 * Server-side proxy for ``GET /api/v1/metrics/summary``.
 *
 * Reads ``ADMIN_METRICS_TOKEN`` exclusively on the Next.js server so the bearer
 * token is never shipped to or visible in the browser bundle.
 */
export async function GET(request: NextRequest): Promise<NextResponse> {
  const token = process.env.ADMIN_METRICS_TOKEN?.trim();
  if (!token) {
    return NextResponse.json(
      {
        detail:
          "ADMIN_METRICS_TOKEN is not configured on the Next.js server environment.",
      },
      { status: 503 },
    );
  }

  const rawDays = request.nextUrl.searchParams.get("days") ?? "7";
  const parsedDays = Number.parseInt(rawDays, 10);
  const days =
    Number.isFinite(parsedDays) && parsedDays >= 1 && parsedDays <= 365
      ? parsedDays
      : 7;

  const backendBase = (
    process.env.API_BASE_URL ||
    process.env.NEXT_PUBLIC_API_BASE_URL ||
    "http://localhost:8000"
  ).replace(/\/+$/, "");

  try {
    const upstream = await fetch(
      `${backendBase}/api/v1/metrics/summary?days=${days}`,
      {
        method: "GET",
        headers: {
          Authorization: `Bearer ${token}`,
          Accept: "application/json",
        },
        cache: "no-store",
      },
    );

    const text = await upstream.text();
    let payload: unknown;
    try {
      payload = JSON.parse(text);
    } catch {
      payload = { detail: text || `Upstream returned HTTP ${upstream.status}` };
    }

    return NextResponse.json(payload, { status: upstream.status });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Failed to reach backend API.";
    return NextResponse.json(
      { detail: `Backend metrics proxy error: ${message}` },
      { status: 502 },
    );
  }
}
