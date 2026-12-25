import { NextResponse } from "next/server";
import { requireAuthSession } from "@/lib/auth";
import {
  collaboratorPermissionAllowsPlanComments,
  fetchGithub,
  fetchGithubCollaboratorPermission,
  fetchGithubPatLogin,
  patLoginTriggersPlanCommentWorkflows,
} from "../_github";
import { planActionSchema } from "../_schemas";

interface IssueCommentResponse {
  html_url?: string;
}

interface MergePullResponse {
  merged?: boolean;
  sha?: string;
}

export async function POST(request: Request) {
  const session = await requireAuthSession();
  if (!session) {
    return NextResponse.json({ error: "Unauthorized" }, { status: 401 });
  }

  const pat = process.env.GITHUB_PAT;
  if (!pat || pat.trim() === "") {
    return NextResponse.json(
      { error: "GitHub credentials are not configured" },
      { status: 500 },
    );
  }

  let body: unknown;
  try {
    body = await request.json();
  } catch {
    return NextResponse.json({ error: "Invalid JSON payload" }, { status: 400 });
  }

  const parsed = planActionSchema.safeParse(body);
  if (!parsed.success) {
    return NextResponse.json(
      { error: "Invalid action payload", details: parsed.error.flatten() },
      { status: 400 },
    );
  }

  const { owner, repo, prNumber, action } = parsed.data;
  const feedback = parsed.data.feedback?.trim() ?? "";

  try {
    if (action === "revise" || action === "fix") {
      const patLoginResult = await fetchGithubPatLogin();
      if (patLoginResult.timedOut) {
        return NextResponse.json(
          { error: "GitHub request timed out" },
          { status: 504 },
        );
      }
      if (patLoginResult.upstreamError) {
        return NextResponse.json(
          { error: "Failed to verify GitHub credentials" },
          { status: 502 },
        );
      }
      if (!patLoginResult.login) {
        return NextResponse.json(
          {
            error:
              "This repository is not supported for revise/fix actions. The server GitHub token must have write, maintain, or admin permission on the repository so target workflows accept the issue comment.",
          },
          { status: 422 },
        );
      }

      let allowed = patLoginTriggersPlanCommentWorkflows(
        patLoginResult.login,
        owner,
      );
      if (!allowed) {
        const permResult = await fetchGithubCollaboratorPermission(
          owner,
          repo,
          patLoginResult.login,
        );
        if (permResult.timedOut) {
          return NextResponse.json(
            { error: "GitHub request timed out" },
            { status: 504 },
          );
        }
        if (permResult.upstreamError) {
          return NextResponse.json(
            { error: "Failed to verify GitHub credentials" },
            { status: 502 },
          );
        }
        allowed =
          !permResult.notAllowed &&
          permResult.permission !== null &&
          collaboratorPermissionAllowsPlanComments(permResult.permission);
      }

      if (!allowed) {
        return NextResponse.json(
          {
            error:
              "This repository is not supported for revise/fix actions. The server GitHub token must have write, maintain, or admin permission on the repository so target workflows accept the issue comment.",
          },
          { status: 422 },
        );
      }

      const { response, timedOut } = await fetchGithub(
        `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/issues/${prNumber}/comments`,
        {
          method: "POST",
          accept: "application/vnd.github+json",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ body: `/${action} ${feedback}` }),
        },
      );

      if (timedOut) {
        return NextResponse.json(
          { error: "GitHub request timed out" },
          { status: 504 },
        );
      }

      if (!response.ok) {
        return NextResponse.json(
          { error: "Failed to post comment on pull request" },
          { status: 502 },
        );
      }

      const comment = (await response.json()) as IssueCommentResponse;
      return NextResponse.json({
        ok: true,
        action,
        prNumber,
        commentUrl: comment.html_url ?? null,
      });
    }

    const { response, timedOut } = await fetchGithub(
      `/repos/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/pulls/${prNumber}/merge`,
      {
        method: "PUT",
        accept: "application/vnd.github+json",
        headers: { "Content-Type": "application/json" },
        // Empty body: use repository default merge method (no disallowed method hardcoded).
        body: JSON.stringify({}),
      },
    );

    if (timedOut) {
      return NextResponse.json(
        { error: "GitHub request timed out" },
        { status: 504 },
      );
    }

    if (response.status === 405 || response.status === 409) {
      return NextResponse.json(
        {
          error:
            "Pull request could not be merged. It may be a draft, have merge conflicts, or required checks may not have passed.",
        },
        { status: 409 },
      );
    }

    if (!response.ok) {
      return NextResponse.json(
        { error: "Failed to merge pull request" },
        { status: 502 },
      );
    }

    let merged = true;
    try {
      const mergeBody = (await response.json()) as MergePullResponse;
      if (typeof mergeBody.merged === "boolean") {
        merged = mergeBody.merged;
      }
    } catch {
      merged = true;
    }

    return NextResponse.json({
      ok: true,
      action,
      prNumber,
      merged,
    });
  } catch {
    return NextResponse.json(
      { error: "Failed to execute plan action" },
      { status: 502 },
    );
  }
}