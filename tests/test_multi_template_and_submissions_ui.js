const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

// 1. Multi-file submission list renders multiple entries, escaping names & offering Remove before submit
{
  const context = {
    document: {addEventListener() {}},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    E: escapeHtml,
    J: value => escapeHtml(JSON.stringify(value ?? "")),
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), context);

  const html = context.submissionFileListMarkup(
    [
      {submission_id: "SUB-1", original_name: "form_<script>.xlsx", version: 1, status: "UPLOADED"},
      {submission_id: "SUB-2", original_name: "notes.pdf", version: 2, status: "UPLOADED"},
    ],
    "REQ-1",
    "uploadResult",
    false,
    true,
  );
  assert.doesNotMatch(html, /<script>/);
  assert.match(html, /form_&lt;script&gt;\.xlsx/);
  assert.equal((html.match(/>Preview<\/button>/g) || []).length, 2);
  assert.equal((html.match(/>Download<\/button>/g) || []).length, 2);
  assert.match(html, /removePendingSubmission/);
}

// 2. Template inspection dialog renders metadata, tables, formula count, and X/Y/FORMULA/IGNORE selectors safely
(async () => {
  let bodyEl = {innerHTML: "", querySelectorAll() { return []; }, querySelector() { return null; }};
  const saveBtn = {disabled: false, onclick: null};
  const dialog = {
    id: "templateInspectionDialog",
    open: false,
    showModal() { this.open = true; },
    close() { this.open = false; },
    addEventListener() {},
    querySelector(sel) {
      if (sel === ".template-inspection-body") return bodyEl;
      if (sel === ".template-inspection-save-button") return saveBtn;
      if (sel === ".template-inspection-title") return {textContent: ""};
      if (sel === ".template-inspection-subtitle") return {textContent: ""};
      return null;
    },
  };
  const context = {
    document: {
      getElementById(id) {
        return id === "templateInspectionDialog" ? dialog : null;
      },
      createElement() { return dialog; },
      body: {appendChild() {}},
    },
    E: escapeHtml,
    async fetchJson() {
      return {
        template: {
          templateId: "TPL-ABCD",
          templateName: "Chipping <Test>",
          fileName: "chipping.xlsx",
          inspection: {
            summary: {metadataCount: 1, dataTableCount: 1, formulaTableCount: 1, xColumnCount: 1, yColumnCount: 1},
            sheets: [{
              sheetName: "Sheet1",
              sheetType: "data_sheet",
              metadata: [{key: "Lot <b>ID</b>", cell: "R35", valueCell: "S35", formulaCell: "", hasFormula: false}],
              tables: [{
                tableId: "TBL-1",
                title: "Top Side",
                range: "E1:G33",
                tableType: "data_table",
                dataRowCount: 30,
                formulaCount: 0,
                columns: [
                  {column: "E", label: "No.", axis: "X", formulaCount: 0},
                  {column: "F", label: "Thickness", axis: "Y", formulaCount: 0},
                ],
              }],
              formulaTables: [{
                tableId: "TBL-2",
                title: "Summary",
                range: "E35:G39",
                tableType: "formula_table",
                dataRowCount: 5,
                formulaCount: 10,
                sampleFormulas: ["F35: =MIN(F4:F33)"],
                columns: [],
              }],
            }],
          },
        },
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("static/js/template-download.js", "utf8"), context);

  await context.openTemplateInspectionDialog({
    productCode: "APM16",
    processCode: "WAFER_SAW_WASH",
    templateId: "TPL-ABCD",
  });
  assert.doesNotMatch(bodyEl.innerHTML, /<b>ID<\/b>/);
  assert.match(bodyEl.innerHTML, /Lot &lt;b&gt;ID&lt;\/b&gt;/);
  assert.match(bodyEl.innerHTML, /Summary/);
  assert.match(bodyEl.innerHTML, /F35: =MIN\(F4:F33\)/);
  assert.equal(saveBtn.disabled, false);

  // 3. Submitted file comment thread + Owner comment form + Replace/Delete controls & XSS guard
  const subCtx = {
    document: {addEventListener() {}},
    window: {},
    previewReturnHtml: null,
    currentSubmission: null,
    selection: null,
    loadCurrentUser() {},
    formatSubmissionTimestamp: v => v || "",
    E: escapeHtml,
    J: value => escapeHtml(JSON.stringify(value ?? "")),
  };
  vm.createContext(subCtx);
  vm.runInContext(fs.readFileSync("static/js/submissions.js", "utf8"), subCtx);

  const ownerHtml = subCtx.submissionFileListMarkup(
    [{
      submission_id: "SUB-10",
      original_name: "result.xlsx",
      version: 1,
      status: "SUBMITTED",
      comments: [{
        commentId: "CMT-1",
        author: "Owner One",
        text: "Fix <script>xss()</script> row 3",
        createdAt: "2026-12-16T08:00:00Z",
      }],
    }],
    "REQ-10",
    "uploadResult",
    true,
    false,
    {canReplace: false, canCommentSubmitted: true},
  );
  assert.doesNotMatch(ownerHtml, /<script>/);
  assert.match(ownerHtml, /Fix &lt;script&gt;xss\(\)&lt;\/script&gt; row 3/);
  assert.match(ownerHtml, /submitSubmissionComment/);
  assert.doesNotMatch(ownerHtml, /triggerReplaceSubmission/);

  const opEditHtml = subCtx.submissionFileListMarkup(
    [{
      submission_id: "SUB-10",
      original_name: "result.xlsx",
      version: 1,
      status: "SUBMITTED",
      uploaded_by: "Operator 1 Test",
      uploaded_at: "2026-12-16T09:15:30",
      comments: [],
    }],
    "REQ-10",
    "uploadResult",
    true,
    true,
    {canReplace: true, canCommentSubmitted: false},
  );
  assert.match(opEditHtml, /Uploaded by Operator 1 Test · 2026-12-16T09:15:30/);
  assert.match(opEditHtml, /triggerReplaceSubmission/);
  assert.match(opEditHtml, /removePendingSubmission\(&quot;SUB-10&quot;, &quot;REQ-10&quot;, &quot;uploadResult&quot;, true, true\)/);
  assert.doesNotMatch(opEditHtml, /submitSubmissionComment/);

  // 4. Operator Notes render per-note Edit Note on own notes and Add Note below existing notes
  const combCtx = {
    role: "operator",
    currentUser: {userId: 4},
    formatSubmissionTimestamp: v => v || "",
    E: escapeHtml,
    J: value => escapeHtml(JSON.stringify(value ?? "")),
  };
  vm.createContext(combCtx);
  vm.runInContext(fs.readFileSync("static/js/combined-requests.js", "utf8"), combCtx);

  const notesHtml = combCtx.renderProcessOperatorNotes(
    "GRP-1",
    {
      request_id: "REQ-1",
      process_name: "Saw",
      operator_notes: [
        {noteId: "N1", authorUserId: 4, author: "Op One", text: "Note A <ok>", updatedAt: "2026-12-16T08:00:00Z"},
        {noteId: "N2", authorUserId: 5, author: "Op Two", text: "Peer Note", updatedAt: "2026-12-16T08:01:00Z"},
      ],
    },
    true,
  );
  assert.match(notesHtml, /Note A &lt;ok&gt;/);
  assert.match(notesHtml, /data-mode="edit"[^>]*data-note-id="N1"/);
  assert.doesNotMatch(notesHtml, /data-note-id="N2"/);
  assert.match(notesHtml, /<summary>Add Note<\/summary>/);
  assert.match(notesHtml, /data-mode="add"/);

  // 5. Previous file comments block renders removed commented files + Preview button with XSS escaping
  const prevCommentsHtml = subCtx.previousFileCommentsMarkup([
    {
      submission_id: "SUB-OLD-1",
      original_name: "old_<script>bad</script>.xlsx",
      version: 1,
      uploaded_by: "Operator One",
      uploaded_at: "2026-12-16T08:30:00Z",
      comments: [{
        commentId: "CMT-OLD",
        author: "Owner One",
        text: "Fix row 2 & upload again",
        createdAt: "2026-12-16T09:00:00Z",
      }],
    },
    {
      submission_id: "SUB-OLD-2",
      original_name: "no_comments.xlsx",
      version: 2,
      comments: [],
    },
  ]);
  assert.match(prevCommentsHtml, /Previous File Comments \(1\)/);
  assert.match(prevCommentsHtml, /old_&lt;script&gt;bad&lt;\/script&gt;\.xlsx/);
  assert.doesNotMatch(prevCommentsHtml, /no_comments\.xlsx/);
  assert.match(prevCommentsHtml, /openPreview\(&quot;SUB-OLD-1&quot;\)/);
  assert.match(prevCommentsHtml, /Fix row 2 &amp; upload again/);

  // 6. Owner multi-note Process Notes render timestamps, per-note Edit, and Add Process Note below
  const procNotesHtml = combCtx.renderProcessNotes(
    "GRP-1",
    {
      request_id: "REQ-1",
      process_name: "Wafer Saw",
      process_notes: [
        {
          noteId: "PNOTE-1",
          author: "Owner One",
          text: "First note <check>",
          createdAt: "2026-12-17T01:00:00Z",
          updatedAt: "2026-12-17T02:00:00Z",
        },
      ],
    },
    true,
  );
  assert.match(procNotesHtml, /First note &lt;check&gt;/);
  assert.match(procNotesHtml, /Owner One/);
  assert.match(procNotesHtml, /2026-12-17T01:00:00Z/);
  assert.match(procNotesHtml, /Edited .*2026-12-17T02:00:00Z/);
  assert.match(procNotesHtml, /<summary>Edit<\/summary>/);
  assert.match(procNotesHtml, /<summary>Add Process Note<\/summary>/);
  assert.match(procNotesHtml, /mode: 'add'/);

  // 7. Workflow stepper renders crisp 4-stage states
  const stepperPending = combCtx.renderRequestWorkflowStepper("PENDING_REVIEW", false);
  assert.match(stepperPending, /data-step-state="done"[^>]*>[\s\S]*Operator Upload/);
  assert.match(stepperPending, /data-step-state="active"[^>]*>[\s\S]*Owner Review/);
  const stepperWaiting = combCtx.renderRequestWorkflowStepper("PENDING_REVIEW", true);
  assert.match(stepperWaiting, /data-step-state="active"[^>]*>[\s\S]*Operator Upload/);
  const stepperRejected = combCtx.renderRequestWorkflowStepper("REJECTED", false);
  assert.match(stepperRejected, /data-step-state="rejected"[^>]*>[\s\S]*Returned for Changes/);
  const stepperApproved = combCtx.renderRequestWorkflowStepper("APPROVED", false);
  assert.match(stepperApproved, /data-step-state="done"[^>]*>[\s\S]*Approved/);

  console.log("Multi-template and multi-file UI tests passed.");
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
