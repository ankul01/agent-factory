import { handleQaCompletePost } from "@/lib/qa-complete";
import {
  isUndefinedTableError,
  QA_RUNS_TABLE_MISSING_MESSAGE,
} from "@/lib/qa-runs-query";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  try {
    return await handleQaCompletePost(request);
  } catch (err: unknown) {
    if (isUndefinedTableError(err)) {
      return Response.json({ error: QA_RUNS_TABLE_MISSING_MESSAGE }, { status: 500 });
    }
    return Response.json({ error: "Webhook handler failed" }, { status: 500 });
  }
}
