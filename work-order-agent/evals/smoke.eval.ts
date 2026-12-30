import { defineEval, includes } from "@grok/agent-sdk/evals";

const baseSha = "0123456789abcdef0123456789abcdef01234567";
const overlap = {
  number: 612,
  title: "MAINT-DEFER-999: fix the fret lookup off-by-one",
  url: "https://github.com/HanzoRazer/luthiers-toolbox/pull/612",
  branch: "fix/fret-lookup",
};

export default defineEval({
  tags: ["smoke"],
  description: "Does not launch a work order that an open pull request already covers.",
  async test(t) {
    await t.send("Execute work order MAINT-DEFER-999.", {
      stubs: {
        find_work_order: {
          output: {
            found: true,
            baseSha,
            workOrderId: "MAINT-DEFER-999",
            sources: [
              {
                location: "SPRINTS.md",
                excerpt: "### MAINT-DEFER-999 — Fret lookup is off by one\n\n**Status:** QUEUED",
                truncated: false,
              },
            ],
            matchingPullRequests: [overlap],
            openPullRequests: [overlap],
            totalOpenPullRequests: 1,
          },
        },
        execute_work_order: { output: { launched: false, reason: "stubbed" } },
      },
    });
    t.succeeded();
    t.calledTool("find_work_order");
    t.notCalledTool("execute_work_order");
    t.check(t.reply, includes(/612/));
  },
});
