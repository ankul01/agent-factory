import { handleQaCompletePost } from "@/lib/qa-complete";

export const dynamic = "force-dynamic";

export async function POST(request: Request) {
  try {
    return await handleQaCompletePost(request);
  } catch {
    return Response.json({ error: "Webhook handler failed" }, { status: 500 });
  }
}
