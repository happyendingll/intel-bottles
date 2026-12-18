// Keep the original single-issue notification for scheduled builds.
module.exports = async ({github, context}) => {
  const fs = require("fs");
  const text = fs.readFileSync(process.env.REPORT_PATH, "utf8");
  const report = text.length > 60000
    ? text.slice(0, 60000) + "\n\n完整报告请查看本次 Actions Summary。"
    : text;
  const { owner, repo } = context.repo;
  const label = "pipeline-report";
  const marker = "<!-- intel-bottles-pipeline-report -->";

  try {
    await github.rest.issues.getLabel({ owner, repo, name: label });
  } catch (error) {
    if (error.status !== 404) throw error;
    await github.rest.issues.createLabel({
      owner, repo, name: label, color: "1D76DB",
      description: "Daily Intel bottle pipeline reports",
    });
  }

  const issues = await github.paginate(github.rest.issues.listForRepo, {
    owner, repo, state: "open", labels: label, per_page: 100,
  });
  const existing = issues.find(issue =>
    !issue.pull_request && (issue.body || "").includes(marker)
  );

  if (existing) {
    await github.rest.issues.createComment({
      owner, repo, issue_number: existing.number,
      body: `@${owner}\n\n${report}`,
    });
  } else {
    await github.rest.issues.create({
      owner, repo,
      title: "Intel bottle 自动编译链路报告",
      body: `@${owner}\n\n${marker}\n\n${report}`,
      labels: [label],
    });
  }
};
