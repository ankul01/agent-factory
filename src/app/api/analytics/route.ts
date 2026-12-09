import { NextResponse } from "next/server";
import { requireAdminSession } from "@/lib/auth";
import { parseAnalyticsProjectId } from "@/lib/analytics";
import { loadAnalyticsDataset } from "@/lib/analytics-data";

export async function GET(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const projectIdRaw = new URL(request.url).searchParams.get("projectId");
  const parsed = parseAnalyticsProjectId(projectIdRaw);
  if (!parsed.ok) {
    return NextResponse.json({ error: "Invalid projectId" }, { status: 400 });
  }

  const { summary, truncated } = await loadAnalyticsDataset(parsed.projectId);
  return NextResponse.json({ ...summary, truncated }, { status: 200 });
}