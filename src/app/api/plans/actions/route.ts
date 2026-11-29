import { NextResponse } from "next/server";
import { z } from "zod";
import { requireAdminSession } from "@/lib/auth";
import {
  fetchGitHubWithTimeout,
  GITHUB_API_BASE,
  getGitHubPat,
  githubRequestHeaders,
  githubOwnerSchema,
  githubRepoSchema,
} from "../shared";

const planActionSchema = z
  .object({
    owner: githubOwnerSchema,
    repo: githubRepoSchema,
    prNumber: z.number().int().positive(),
    action: z.enum(["revise", "fix", "approve-merge"]),
    feedback: z.string().optional(),
  })
  .superRefine((value, ctx) => {
    if (value.action === "revise" || value.action === "fix") {
      const trimmed = value.feedback?.trim() ?? "";
      if (trimmed.length < 1) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "Feedback is required for revise and fix actions.",
          path: ["feedback"],
        });
        return;
      }
      if (trimmed.length > 4000) {
        ctx.addIssue({
          code: z.ZodIssueCode.custom,
          message: "Feedback must be at most 4000 characters.",
          path: ["feedback"],
        });
      }
    }
  });

type IssueCommentResponse = {
  html_url?: string;
};

type MergeResponse = {
  merged?: boolean;
  sha?: string;
};

export async function POST(request: Request) {
  const session = await requireAdminSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  if (!getGitHubPat()) {
    return NextResponse.json(
      { error: "GitHub integration is not configured." },
      { status: 500 },
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON body." }, { status: 400 });
  }

  const parsed = planActionSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid request body." },
      { status: 400 },
    );
  }

  const { owner, repo, prNumber, action } = parsed.data;
  const feedback =
    parsed.data.feedback !== undefined ? parsed.data.feedback.trim() : undefined;

  try {
    if (action === "approve-merge") {
      const mergeUrl = `${GITHUB_API_BASE}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/pulls/${prNumber}/merge`;
      const response = await fetchGitHubWithTimeout(mergeUrl, {
        method: "PUT",
        headers: githubRequestHeaders({
          "Content-Type": "application/json",
        }),
        body: JSON.stringify({}),
      });

      if (response.status === 405 || response.status === 409) {
        return NextResponse.json(
          {
            error:
              "The pull request could not be merged. It may be a draft, have conflicts, or required checks may not have passed.",
          },
          { status: 409 },
        );
      }

      if (!response.ok) {
        return NextResponse.json(
          { error: "Unable to merge the pull request." },
          { status: 502 },
        );
      }

      const mergeData = (await response.json()) as MergeResponse;
      return NextResponse.json({
        ok: true,
        action,
        prNumber,
        merged: mergeData.merged ?? true,
      });
    }

    const command = action === "revise" ? "revise" : "fix";
    const commentBody = `/${command} ${feedback ?? ""}`;
    const commentUrl = `${GITHUB_API_BASE}/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/issues/${prNumber}/comments`;

    const response = await fetchGitHubWithTimeout(commentUrl, {
      method: "POST",
      headers: githubRequestHeaders({
        "Content-Type": "application/json",
      }),
      body: JSON.stringify({ body: commentBody }),
    });

    if (!response.ok) {
      return NextResponse.json(
        { error: "Unable to post feedback on the pull request." },
        { status: 502 },
      );
    }

    const commentData = (await response.json()) as IssueCommentResponse;
    return NextResponse.json({
      ok: true,
      action,
      prNumber,
      ...(commentData.html_url ? { commentUrl: commentData.html_url } : {}),
    });
  } catch (err: unknown) {
    if (err instanceof Error && err.message === "GITHUB_PAT_MISSING") {
      return NextResponse.json(
        { error: "GitHub integration is not configured." },
        { status: 500 },
      );
    }
    if (err instanceof Error && err.name === "AbortError") {
      return NextResponse.json(
        { error: "GitHub request timed out." },
        { status: 504 },
      );
    }
    return NextResponse.json(
      { error: "Unable to complete the requested action." },
      { status: 502 },
    );
  }
}