import axios from "axios";
import {
  BookOpen,
  CheckCircle2,
  Database,
  Download,
  FileText,
  Gauge,
  GitBranch,
  Grid2X2,
  History,
  Loader2,
  Plus,
  SendHorizontal,
  Trash2,
  Upload,
  UsersRound,
  Zap,
} from "lucide-react";
import { FormEvent, useEffect, useMemo, useRef, useState } from "react";
import type { ReactNode } from "react";

const API_BASE = import.meta.env.VITE_API_BASE ?? "http://127.0.0.1:8000";

type Mode = "product_manager" | "founder";
type Page = "dashboard" | "collaboration" | "knowledge" | "evidence" | "report" | "logs";

type Task = {
  id: string;
  project_id?: string;
  target_product: string;
  competitors: string[];
  industry: string;
  analysis_mode: Mode;
  analysis_goal: string;
  status: string;
  created_at: string;
  rework_status?: string;
  rework_error?: string;
};

type QA = {
  passed: boolean;
  score: number;
  issues: Array<{ issue_type: string; severity: string; location: string; message: string; target_agent: string }>;
  next_node?: string;
  comparison?: {
    version?: number;
    previous_score?: number | null;
    current_score?: number;
    score_delta?: number | null;
    resolved_issue_count?: number;
    improvement_summary?: string;
  };
};

type SurveyQuestion = {
  question_id: string;
  question: string;
  question_type: string;
  dimension: string;
  options?: string[];
};

type InterviewQuestion = {
  question_id: string;
  question: string;
  dimension: string;
  followups?: string[];
};

type Evidence = {
  source_id: string;
  competitor: string;
  dimension: string;
  source_type: string;
  title: string;
  content_snippet: string;
  credibility: string;
};

type Knowledge = {
  knowledge_type: string;
  competitor: string;
  content: Record<string, unknown>;
  evidence_ids: string[];
};

type Claim = {
  claim_id: string;
  dimension: string;
  claim: string;
  reasoning: string;
  evidence_ids: string[];
  confidence: number;
  limitations: string;
};

type Report = {
  version: number;
  markdown_content: string;
  qa_score: number;
  status: string;
};

type Trace = {
  agent_name: string;
  status: string;
  created_at: string;
  output_json: { agent?: string; type?: string; content?: string; source_id?: string; stage?: string };
};

type Metrics = {
  evidence_count: number;
  claim_count: number;
  trace_count: number;
  qa_score: number;
  qa_passed: boolean;
  qa_pass_rate: number;
  qa_versions: Array<{
    version: number;
    score: number;
    passed: boolean;
    issue_count: number;
    next_node: string;
    comparison?: { improvement_summary?: string; score_delta?: number | null; resolved_issue_count?: number };
  }>;
  rework_count: number;
  traceability_rate: number;
  citation_coverage_rate: number;
  evidence_coverage_rate: number;
  manual_supplement_rate: number;
  avg_analysis_latency_ms: number;
  covered_competitor_count: number;
  expected_competitor_count: number;
  token_total: number;
};

type ToolCall = {
  tool_name: string;
  agent_name: string;
  status: string;
  latency_ms: number;
  error_message: string;
  created_at: string;
  input_json: Record<string, unknown>;
  output_json: Record<string, unknown>;
};

type SurveyResponse = {
  id: string;
  respondent_name: string;
  respondent_contact: string;
  source_id: string;
  answers: Record<string, unknown>;
  created_at: string;
};

type InterviewSession = {
  id: string;
  interviewee_name: string;
  interviewee_contact: string;
  status: string;
  source_id: string;
  created_at: string;
  updated_at: string;
};

type ChatMessage = {
  id?: string;
  role: "assistant" | "user";
  content: string;
  created_at?: string;
};

const emptyQA: QA = { passed: false, score: 0, issues: [] };

const statusText: Record<string, string> = {
  pending: "排队中",
  running: "设计中",
  waiting_upload: "等待上传",
  analyzing: "分析中",
  completed: "已完成",
  warning: "需复核",
  failed: "失败",
};

const modeText: Record<Mode, string> = {
  product_manager: "产品经理模式",
  founder: "创业者模式",
};

const workflow = [
  ["orchestrator", "主控调度", "Main Agent"],
  ["planner", "调研规划", "Planner Agent"],
  ["survey", "问卷设计", "Survey Designer"],
  ["survey_qa", "问卷质检", "Survey QA"],
  ["interview", "访谈设计", "Interview Designer"],
  ["interview_qa", "访谈质检", "Interview QA"],
  ["information_collection", "资料解析", "Information Collection"],
  ["evidence_builder", "证据构建", "Evidence Builder"],
  ["structurer", "结构化分析", "Structurer Agent"],
  ["analyst", "竞争分析", "Analyst Agent"],
  ["writer", "报告撰写", "Writer Agent"],
  ["qa", "报告质检", "Report QA"],
] as const;

function csvEscape(value: unknown) {
  return `"${String(value ?? "").replace(/"/g, '""')}"`;
}

function escapeHtml(value: unknown) {
  return String(value ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#039;");
}

function downloadText(filename: string, content: string, type = "text/plain;charset=utf-8") {
  const blob = new Blob(["\ufeff", content], { type });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  URL.revokeObjectURL(url);
}

function eventToTrace(event: Record<string, unknown>): Trace {
  const trace = typeof event.tool_trace === "object" && event.tool_trace !== null ? event.tool_trace as Record<string, unknown> : {};
  return {
    agent_name: String(event.agent ?? "system"),
    status: event.type === "error" ? "failed" : "running",
    created_at: String(event.timestamp ?? new Date().toISOString()),
    output_json: event as Trace["output_json"],
    token_input: Number(trace.token_input ?? 0),
    token_output: Number(trace.token_output ?? 0),
    latency_ms: Number(trace.latency_ms ?? 0),
    error_message: String(trace.error ?? ""),
  } as Trace;
}

function traceTimeValue(trace: Trace) {
  const value = Date.parse(trace.created_at || "");
  return Number.isFinite(value) ? value : 0;
}

function formatTraceTime(value?: string) {
  const date = value ? new Date(value) : null;
  if (!date || Number.isNaN(date.getTime())) return value?.slice(11, 19) ?? "--:--:--";
  return date.toLocaleTimeString("zh-CN", { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function mergeTraces(current: Trace[], incoming: Trace[]) {
  const seen = new Set(current.map((trace) => `${trace.created_at}|${trace.agent_name}|${trace.output_json?.type ?? ""}|${trace.output_json?.content ?? ""}`));
  const merged = [...current];
  for (const trace of incoming) {
    const key = `${trace.created_at}|${trace.agent_name}|${trace.output_json?.type ?? ""}|${trace.output_json?.content ?? ""}`;
    if (!seen.has(key)) {
      seen.add(key);
      merged.push(trace);
    }
  }
  return merged.sort((a, b) => traceTimeValue(a) - traceTimeValue(b));
}

function evidenceDomId(sourceId: string) {
  return `evidence-${sourceId.replace(/[^a-zA-Z0-9_-]/g, "-")}`;
}

function jumpToEvidence(sourceId: string) {
  const el = document.getElementById(evidenceDomId(sourceId));
  if (el) {
    el.scrollIntoView({ behavior: "smooth", block: "center" });
    el.classList.add("ring-2", "ring-blue-500");
    window.setTimeout(() => el.classList.remove("ring-2", "ring-blue-500"), 1400);
  }
}

function App() {
  const surveyMatch = window.location.pathname.match(/^\/survey\/([^/]+)/);
  if (surveyMatch) return <PublicSurveyPage taskId={surveyMatch[1]} />;
  const interviewMatch = window.location.pathname.match(/^\/interview\/([^/]+)/);
  if (interviewMatch) return <PublicInterviewPage taskId={interviewMatch[1]} />;
  return <Workbench />;
}

function Workbench() {
  const [page, setPage] = useState<Page>("dashboard");
  const [tasks, setTasks] = useState<Task[]>([]);
  const [selectedId, setSelectedId] = useState("");
  const [showNew, setShowNew] = useState(false);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const [uploadNotice, setUploadNotice] = useState("");

  const [mode, setMode] = useState<Mode>("product_manager");
  const [targetProduct, setTargetProduct] = useState("TRAE");
  const [competitors, setCompetitors] = useState("Cursor, Windsurf, GitHub Copilot");
  const [industry, setIndustry] = useState("AI 编程工具");
  const [goal, setGoal] = useState("围绕竞品使用体验、功能差距、价格感知和切换意愿设计调研，并输出产品迭代建议。");

  const [survey, setSurvey] = useState<{ questions: SurveyQuestion[]; qa?: QA }>({ questions: [] });
  const [interview, setInterview] = useState<{ guide: InterviewQuestion[]; qa?: QA }>({ guide: [] });
  const [evidences, setEvidences] = useState<Evidence[]>([]);
  const [knowledge, setKnowledge] = useState<Knowledge[]>([]);
  const [claims, setClaims] = useState<Claim[]>([]);
  const [report, setReport] = useState<Report | null>(null);
  const [qa, setQa] = useState<QA>(emptyQA);
  const [traces, setTraces] = useState<Trace[]>([]);
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [toolCalls, setToolCalls] = useState<ToolCall[]>([]);
  const [surveyResponses, setSurveyResponses] = useState<SurveyResponse[]>([]);
  const [reworking, setReworking] = useState(false);
  const [reworkReportVersion, setReworkReportVersion] = useState(0);
  const reworkTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  function startReworkTimeout() {
    if (reworkTimeoutRef.current) clearTimeout(reworkTimeoutRef.current);
    reworkTimeoutRef.current = setTimeout(() => {
      setReworking(false);
      setError("改写超时，请刷新后重试。");
    }, 120_000);
  }
  const [interviewSessions, setInterviewSessions] = useState<InterviewSession[]>([]);

  const selectedTask = useMemo(() => tasks.find((task) => task.id === selectedId), [tasks, selectedId]);
  const completedCount = tasks.filter((task) => task.status === "completed").length;
  const activeCount = tasks.filter((task) => ["pending", "running", "waiting_upload", "analyzing"].includes(task.status)).length;
  const researchPlan = knowledge.find((item) => item.knowledge_type === "research_plan")?.content ?? {};

  async function refreshTasks() {
    const { data } = await axios.get<Task[]>(`${API_BASE}/api/tasks`);
    setTasks(data);
    // Detect rework failure from server
    if (reworking) {
      const current = data.find((t) => t.id === selectedId);
      if (current?.rework_error) {
        setReworking(false);
        setError(`改写失败：${current.rework_error}`);
      }
    }
    if (!data.some((task) => task.id === selectedId)) {
      setSelectedId(data[0]?.id ?? "");
      if (!data.length) clearDetails();
    }
  }

  async function refreshDetails(taskId = selectedId) {
    if (!taskId) return;
    const [surveyRes, interviewRes, evidenceRes, knowledgeRes, claimsRes, reportRes, qaRes, traceRes, metricsRes, toolRes, responseRes, interviewSessionRes] = await Promise.allSettled([
      axios.get<{ questions: SurveyQuestion[]; qa?: QA }>(`${API_BASE}/api/tasks/${taskId}/survey`),
      axios.get<{ guide: InterviewQuestion[]; qa?: QA }>(`${API_BASE}/api/tasks/${taskId}/interview/guide`),
      axios.get<Evidence[]>(`${API_BASE}/api/tasks/${taskId}/evidences`),
      axios.get<Knowledge[]>(`${API_BASE}/api/tasks/${taskId}/knowledge`),
      axios.get<Claim[]>(`${API_BASE}/api/tasks/${taskId}/claims`),
      axios.get<Report>(`${API_BASE}/api/tasks/${taskId}/report`),
      axios.get<QA>(`${API_BASE}/api/tasks/${taskId}/qa`),
      axios.get<Trace[]>(`${API_BASE}/api/tasks/${taskId}/traces`),
      axios.get<Metrics>(`${API_BASE}/api/tasks/${taskId}/metrics`),
      axios.get<ToolCall[]>(`${API_BASE}/api/tasks/${taskId}/tool-calls`),
      axios.get<SurveyResponse[]>(`${API_BASE}/api/tasks/${taskId}/survey/responses`),
      axios.get<InterviewSession[]>(`${API_BASE}/api/tasks/${taskId}/interview/sessions`),
    ]);
    setSurvey(surveyRes.status === "fulfilled" ? surveyRes.value.data : { questions: [] });
    setInterview(interviewRes.status === "fulfilled" ? interviewRes.value.data : { guide: [] });
    setEvidences(evidenceRes.status === "fulfilled" ? evidenceRes.value.data : []);
    setKnowledge(knowledgeRes.status === "fulfilled" ? knowledgeRes.value.data : []);
    setClaims(claimsRes.status === "fulfilled" ? claimsRes.value.data : []);
    const newReport: Report | null = reportRes.status === "fulfilled" ? reportRes.value.data : null;
    setReport(newReport);
    if (reworking && newReport && newReport.version !== reworkReportVersion) {
      setReworking(false);
      if (reworkTimeoutRef.current) clearTimeout(reworkTimeoutRef.current);
    }
    setQa(qaRes.status === "fulfilled" ? qaRes.value.data : emptyQA);
    if (traceRes.status === "fulfilled") {
      setTraces((current) => mergeTraces(current, traceRes.value.data));
    } else {
      setTraces([]);
    }
    setMetrics(metricsRes.status === "fulfilled" ? metricsRes.value.data : null);
    setToolCalls(toolRes.status === "fulfilled" ? toolRes.value.data : []);
    setSurveyResponses(responseRes.status === "fulfilled" ? responseRes.value.data : []);
    setInterviewSessions(interviewSessionRes.status === "fulfilled" ? interviewSessionRes.value.data : []);
  }

  async function createAnalysis(event: FormEvent) {
    event.preventDefault();
    setCreating(true);
    setError("");
    try {
      const payload = {
        project_id: "default_project",
        analysis_mode: mode,
        target_product: targetProduct.trim(),
        competitors: competitors.split(",").map((item) => item.trim()).filter(Boolean),
        industry: industry.trim(),
        analysis_goal: goal.trim(),
        need_survey: true,
        need_interview: true,
        input_mode: "name_only",
        source_urls: [],
        manual_urls: [],
      };
      const { data } = await axios.post<Task>(`${API_BASE}/api/tasks`, payload);
      setSelectedId(data.id);
      setUploadNotice("");
      setShowNew(false);
      setPage("collaboration");
      await refreshTasks();
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    } finally {
      setCreating(false);
    }
  }

  async function deleteAnalysis(taskId: string) {
    const task = tasks.find((item) => item.id === taskId);
    if (!window.confirm(`确定删除这个竞品分析任务吗？\n${task?.target_product ?? taskId}\n该任务下的问卷、访谈、证据、报告和日志都会一起删除。`)) return;
    setError("");
    try {
      await axios.delete(`${API_BASE}/api/tasks/${taskId}`);
      const remaining = tasks.filter((item) => item.id !== taskId);
      setTasks(remaining);
      if (selectedId === taskId) {
        setSelectedId(remaining[0]?.id ?? "");
        clearDetails();
      }
      await refreshTasks();
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  function clearDetails() {
    setSurvey({ questions: [] });
    setInterview({ guide: [] });
    setEvidences([]);
    setKnowledge([]);
    setClaims([]);
    setReport(null);
    setQa(emptyQA);
    setTraces([]);
    setMetrics(null);
    setToolCalls([]);
    setSurveyResponses([]);
    setInterviewSessions([]);
    setUploadNotice("");
    setReworking(false);
    if (reworkTimeoutRef.current) clearTimeout(reworkTimeoutRef.current);
  }

  async function uploadFiles(kind: "survey" | "interview" | "document", files: FileList | null) {
    if (!selectedId || !files?.length) return;
    setError("");
    const fileCount = files.length;
    try {
      for (const file of Array.from(files)) {
        const form = new FormData();
        form.append("file", file);
        form.append("competitor", selectedTask?.target_product ?? targetProduct);
        const path = kind === "survey" ? "survey/upload" : kind === "interview" ? "interview/upload" : "upload";
        await axios.post(`${API_BASE}/api/tasks/${selectedId}/${path}`, form);
      }
      setUploadNotice(`已暂存 ${fileCount} 个文件为 Evidence。历史报告会保留，但尚未纳入这些新资料；你可以继续上传，全部确认后点击“开始分析”生成新版报告。`);
      await refreshTasks();
      await refreshDetails();
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  async function startAnalysis() {
    if (!selectedId) return;
    setError("");
    setUploadNotice("");
    try {
      await axios.post(`${API_BASE}/api/tasks/${selectedId}/analyze`);
      await refreshTasks();
      setPage("collaboration");
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  async function reviewReport(action: "approve" | "reject", feedback = "") {
    if (!selectedId) return;
    setError("");
    try {
      const { data } = await axios.post(`${API_BASE}/api/tasks/${selectedId}/review`, { action, feedback });
      if (data.status === "rewriting") {
        setReworkReportVersion(report?.version ?? 0);
        setReworking(true);
        startReworkTimeout();
      }
      await refreshTasks();
      await refreshDetails();
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  function downloadSurvey() {
    const title = `${selectedTask?.target_product ?? targetProduct} 竞品分析调研问卷`;
    const rows = survey.questions.map((q, index) => {
      const name = escapeHtml(q.question_id);
      const options = q.options?.length ? q.options : q.question_type === "boolean" ? ["是", "否", "不确定"] : q.question_type === "rating" ? ["1", "2", "3", "4", "5"] : [];
      const input =
        q.question_type === "text"
          ? `<textarea name="${name}" rows="4" placeholder="请填写你的答案"></textarea>`
          : q.question_type === "multiple_choice"
            ? options.map((option) => `<label class="option"><input type="checkbox" name="${name}" value="${escapeHtml(option)}" /> ${escapeHtml(option)}</label>`).join("")
            : options.map((option) => `<label class="option"><input type="radio" name="${name}" value="${escapeHtml(option)}" ${q.question_type === "rating" ? "" : ""} /> ${escapeHtml(option)}</label>`).join("");
      return `<section class="question">
  <div class="q-head">
    <span class="q-index">${index + 1}</span>
    <div>
      <h3>${escapeHtml(q.question)}</h3>
      <p>${escapeHtml(q.question_type)} · ${escapeHtml(q.dimension)}</p>
    </div>
  </div>
  <div class="answers">${input}</div>
</section>`;
    });
    const html = `<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>${escapeHtml(title)}</title>
  <style>
    body { margin: 0; background: #f5f7fb; color: #172033; font-family: "Microsoft YaHei", "Segoe UI", Arial, sans-serif; }
    main { max-width: 860px; margin: 0 auto; padding: 36px 20px 56px; }
    header { border: 1px solid #d8dfec; background: #fff; padding: 24px; margin-bottom: 18px; }
    h1 { margin: 0; color: #0f469d; font-size: 26px; }
    .meta { margin-top: 10px; color: #64748b; line-height: 1.7; }
    .question { border: 1px solid #d8dfec; background: #fff; padding: 20px; margin-bottom: 14px; }
    .q-head { display: flex; gap: 14px; align-items: flex-start; }
    .q-index { display: grid; place-items: center; flex: 0 0 32px; height: 32px; background: #0f469d; color: #fff; font-weight: 700; }
    h3 { margin: 2px 0 6px; font-size: 17px; }
    p { margin: 0; color: #64748b; font-size: 13px; }
    .answers { margin-top: 16px; display: grid; gap: 10px; }
    .option { display: flex; gap: 9px; align-items: center; min-height: 36px; border: 1px solid #e2e8f0; padding: 8px 10px; cursor: pointer; }
    .option:hover { background: #f8fafc; }
    input[type="radio"], input[type="checkbox"] { width: 16px; height: 16px; }
    textarea { width: 100%; box-sizing: border-box; min-height: 110px; border: 1px solid #cbd5e1; padding: 12px; resize: vertical; font: inherit; }
    .actions { position: sticky; bottom: 0; display: flex; justify-content: flex-end; gap: 10px; border: 1px solid #d8dfec; background: rgba(255,255,255,.96); padding: 14px; }
    button { height: 40px; border: 0; background: #0f469d; color: #fff; padding: 0 18px; font-weight: 700; cursor: pointer; }
    button.secondary { background: #e2e8f0; color: #172033; }
  </style>
</head>
<body>
  <main>
    <header>
      <h1>${escapeHtml(title)}</h1>
      <div class="meta">
        <div>分析模式：${escapeHtml(selectedTask ? modeText[selectedTask.analysis_mode] : modeText[mode])}</div>
        <div>行业：${escapeHtml(selectedTask?.industry ?? industry)}</div>
        <div>竞品/替代方案：${escapeHtml((selectedTask?.competitors ?? competitors.split(",")).join(" / "))}</div>
      </div>
    </header>
    <form id="surveyForm">
      ${rows.join("\n")}
      <div class="actions">
        <button class="secondary" type="reset">清空</button>
        <button type="button" onclick="downloadResponses()">导出填写结果 CSV</button>
      </div>
    </form>
  </main>
  <script>
    const questions = ${JSON.stringify(survey.questions)};
    function csvCell(value) {
      return '"' + String(value || '').replace(/"/g, '""') + '"';
    }
    function downloadResponses() {
      const form = document.getElementById('surveyForm');
      const lines = [['question_id','question','question_type','dimension','answer'].map(csvCell).join(',')];
      questions.forEach((q) => {
        const fields = Array.from(form.querySelectorAll('[name="' + q.question_id + '"]'));
        let answer = '';
        if (q.question_type === 'multiple_choice') {
          answer = fields.filter((el) => el.checked).map((el) => el.value).join('|');
        } else if (q.question_type === 'text') {
          answer = fields[0] ? fields[0].value : '';
        } else {
          const checked = fields.find((el) => el.checked);
          answer = checked ? checked.value : '';
        }
        lines.push([q.question_id, q.question, q.question_type, q.dimension, answer].map(csvCell).join(','));
      });
      const blob = new Blob(['\\ufeff' + lines.join('\\n')], { type: 'text/csv;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'survey_responses.csv';
      a.click();
      URL.revokeObjectURL(url);
    }
  </script>
</body>
</html>`;
    downloadText("fillable_survey.html", html, "text/html;charset=utf-8");
  }

  function downloadInterview() {
    const content = interview.guide
      .map((q, index) => `## ${index + 1}. ${q.question}\n\n维度：${q.dimension}\n\n追问：\n${(q.followups ?? []).map((item) => `- ${item}`).join("\n")}`)
      .join("\n\n");
    downloadText("interview_guide.md", content);
  }

  function downloadReport() {
    if (!report?.markdown_content) {
      setError("报告还没有生成。请先上传问卷/访谈结果或补充资料，然后点击“开始分析”。");
      return;
    }
    const safeName = (selectedTask?.target_product ?? "competex-report").replace(/[\\/:*?"<>|]/g, "_");
    downloadText(`${safeName}_competitive_analysis_report.md`, report.markdown_content, "text/markdown;charset=utf-8");
  }

  useEffect(() => {
    refreshTasks();
  }, []);

  useEffect(() => {
    clearDetails();
    refreshDetails();
    const timer = window.setInterval(async () => {
      await refreshTasks();
      await refreshDetails();
    }, 2500);
    return () => window.clearInterval(timer);
  }, [selectedId]);

  useEffect(() => {
    if (!selectedId || !selectedTask || !["pending", "running", "analyzing"].includes(selectedTask.status)) return;
    const source = new EventSource(`${API_BASE}/api/tasks/${selectedId}/stream`);
    source.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data);
        if (event.type === "heartbeat") return;
        if (event.type === "complete") {
          refreshTasks();
          refreshDetails(selectedId);
          source.close();
          return;
        }
        setTraces((current) => mergeTraces(current, [eventToTrace(event)]));
      } catch (err) {
        console.warn("Failed to parse agent stream event", err);
      }
    };
    source.onerror = () => {
      source.close();
    };
    return () => source.close();
  }, [selectedId, selectedTask?.status]);

  return (
    <main className="min-h-screen bg-[#f6f8fc] text-slate-900">
      <div className="grid min-h-screen grid-cols-[248px_minmax(0,1fr)]">
        <Sidebar
          page={page}
          setPage={setPage}
          onNew={() => setShowNew(true)}
        />
        <section className="min-w-0">
          {error && <div className="mx-7 mt-4 rounded-md border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
          {showNew && (
            <NewAnalysisModal
              mode={mode}
              setMode={setMode}
              targetProduct={targetProduct}
              setTargetProduct={setTargetProduct}
              competitors={competitors}
              setCompetitors={setCompetitors}
              industry={industry}
              setIndustry={setIndustry}
              goal={goal}
              setGoal={setGoal}
              creating={creating}
              onSubmit={createAnalysis}
              onClose={() => setShowNew(false)}
            />
          )}
          {page === "dashboard" && (
            <Dashboard
              tasks={tasks}
              selectedId={selectedId}
              setSelectedId={setSelectedId}
              activeCount={activeCount}
              completedCount={completedCount}
              metrics={metrics}
              onNew={() => setShowNew(true)}
              onDelete={deleteAnalysis}
            />
          )}
          {page === "collaboration" && (
            <CollaborationHub
              task={selectedTask}
              traces={traces}
              survey={survey}
              surveyResponses={surveyResponses}
              interview={interview}
              interviewSessions={interviewSessions}
              evidences={evidences}
              claims={claims}
              uploadNotice={uploadNotice}
              onDownloadSurvey={downloadSurvey}
              onDownloadInterview={downloadInterview}
              onUploadSurvey={(files) => uploadFiles("survey", files)}
              onUploadInterview={(files) => uploadFiles("interview", files)}
              onUploadDocument={(files) => uploadFiles("document", files)}
              onStartAnalysis={startAnalysis}
              onReview={reviewReport}
              reworking={reworking}
            />
          )}
        {page === "knowledge" && (
          <KnowledgeBase
            task={selectedTask}
            researchPlan={researchPlan}
            survey={survey}
            interview={interview}
            evidences={evidences}
            knowledge={knowledge}
            claims={claims}
          />
        )}
        {page === "evidence" && (
          <EvidencePage evidences={evidences} />
        )}
        {page === "report" && (
            <ReportPage
              task={selectedTask}
              evidences={evidences}
              report={report}
              onDownloadReport={downloadReport}
            />
          )}
          {page === "logs" && <LogsView traces={traces} qa={qa} metrics={metrics} />}
        </section>
      </div>
    </main>
  );
}

function Sidebar({
  page,
  setPage,
  onNew,
}: {
  page: Page;
  setPage: (page: Page) => void;
  onNew: () => void;
}) {
  const items: Array<[Page, string, ReactNode]> = [
    ["dashboard", "Dashboard", <Grid2X2 size={18} />],
    ["collaboration", "Collaboration Hub", <UsersRound size={18} />],
  ["knowledge", "Knowledge Base", <BookOpen size={18} />],
  ["evidence", "Evidence", <Database size={18} />],
  ["report", "Report", <FileText size={18} />],
    ["logs", "Logs", <History size={18} />],
  ];
  return (
    <aside className="flex min-h-screen flex-col border-r border-slate-200 bg-white px-5 py-7">
      <div>
        <h1 className="text-2xl font-bold text-blue-800">CompeteX-Agent</h1>
        <p className="mt-1 text-xs font-semibold text-slate-500">Enterprise Intelligence</p>
      </div>
      <button onClick={onNew} className="mt-9 inline-flex h-10 items-center justify-center gap-2 rounded-sm bg-blue-800 text-sm font-bold text-white shadow-sm hover:bg-blue-900">
        <Plus size={18} />
        添加竞品分析任务
      </button>
      <nav className="mt-8 grid gap-2">
        {items.map(([id, label, icon]) => (
          <button
            key={id}
            onClick={() => setPage(id)}
            className={`flex h-12 items-center gap-3 rounded-sm border-r-4 px-3 text-left text-sm font-semibold transition ${
              page === id ? "border-blue-700 bg-blue-50 text-blue-700" : "border-transparent text-slate-600 hover:bg-slate-50"
            }`}
          >
            {icon}
            {label}
          </button>
        ))}
      </nav>
    </aside>
  );
}


function Dashboard({
  tasks,
  selectedId,
  setSelectedId,
  activeCount,
  completedCount,
  metrics,
  onNew,
  onDelete,
}: {
  tasks: Task[];
  selectedId: string;
  setSelectedId: (id: string) => void;
  activeCount: number;
  completedCount: number;
  metrics: Metrics | null;
  onNew: () => void;
  onDelete: (id: string) => void;
}) {
  return (
    <div className="px-7 py-8">
      <div className="flex items-start justify-between gap-6">
        <div>
          <h2 className="text-3xl font-black tracking-tight">仪表盘</h2>
          <p className="mt-2 text-sm text-slate-500">系统概览与活动代理状态</p>
        </div>
      </div>

      <div className="mt-8 grid grid-cols-3 gap-6">
        <MetricCard label="活跃分析" value={activeCount} icon={<Zap />} accent="blue" note="较昨日 +2" />
        <MetricCard label="已完成报告" value={completedCount} icon={<FileText />} accent="violet" note="本周累计" />
        <MetricCard label="QA 通过率" value={`${metrics?.qa_pass_rate ?? (metrics?.qa_passed ? 100 : metrics?.qa_score ?? 0)}%`} icon={<Gauge />} accent="green" note="按 QA 版本统计" />
      </div>

      <div className="mt-6 grid grid-cols-5 gap-4">
        <MetricMini label="证据覆盖率" value={`${metrics?.evidence_coverage_rate ?? 0}%`} />
        <MetricMini label="引用覆盖率" value={`${metrics?.citation_coverage_rate ?? metrics?.traceability_rate ?? 0}%`} />
        <MetricMini label="人工补充率" value={`${metrics?.manual_supplement_rate ?? 0}%`} />
        <MetricMini label="平均耗时" value={`${Math.round(metrics?.avg_analysis_latency_ms ?? 0)}ms`} />
        <MetricMini label="Token" value={metrics?.token_total ?? 0} />
      </div>

      <div className="mt-8">
        <h3 className="mb-4 text-xl font-bold">竞品分析任务</h3>
        <div className="grid grid-cols-2 gap-4">
          {!tasks.length && (
            <button onClick={onNew} className="min-h-44 border border-dashed border-blue-300 bg-white p-5 text-left shadow-sm hover:border-blue-600 hover:bg-blue-50/50">
              <div className="grid h-10 w-10 place-items-center rounded-sm bg-blue-800 text-white">
                <Plus size={20} />
              </div>
              <p className="mt-4 font-bold text-slate-900">添加竞品分析任务</p>
              <p className="mt-2 text-sm leading-6 text-slate-500">输入调研需求、目标产品和竞品，系统会生成问卷、访谈提纲并进入 Agent 流程。</p>
            </button>
          )}
          {tasks.map((task) => (
            <button
              key={task.id}
              onClick={() => setSelectedId(task.id)}
              className={`group border bg-white p-4 text-left shadow-sm transition hover:-translate-y-0.5 hover:shadow-md ${task.id === selectedId ? "border-blue-600" : "border-slate-200"}`}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="font-bold text-slate-900">{task.target_product}</p>
                  <p className="mt-1 text-xs text-slate-500">{modeText[task.analysis_mode]} · {task.industry}</p>
                </div>
                <span className="rounded bg-blue-50 px-2 py-1 text-xs font-semibold text-blue-700">{statusText[task.status] ?? task.status}</span>
              </div>
              <p className="mt-4 line-clamp-2 text-sm leading-6 text-slate-600">{task.analysis_goal || "暂无调研目标"}</p>
              <div className="mt-4 flex items-center justify-between">
                <span className="text-xs text-slate-500">竞品：{task.competitors.slice(0, 3).join(" / ")}</span>
                <span
                  role="button"
                  tabIndex={0}
                  onClick={(event) => {
                    event.stopPropagation();
                    onDelete(task.id);
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") onDelete(task.id);
                  }}
                  className="grid h-8 w-8 place-items-center rounded text-slate-400 hover:bg-red-50 hover:text-red-600"
                >
                  <Trash2 size={16} />
                </span>
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}

function CollaborationHub({
  task,
  traces,
  survey,
  surveyResponses,
  interview,
  interviewSessions,
  evidences,
  claims,
  uploadNotice,
  onDownloadSurvey,
  onDownloadInterview,
  onUploadSurvey,
  onUploadInterview,
  onUploadDocument,
  onStartAnalysis,
  onReview,
  reworking,
}: {
  task?: Task;
  traces: Trace[];
  survey: { questions: SurveyQuestion[]; qa?: QA };
  surveyResponses: SurveyResponse[];
  interview: { guide: InterviewQuestion[]; qa?: QA };
  interviewSessions: InterviewSession[];
  evidences: Evidence[];
  claims: Claim[];
  uploadNotice: string;
  onDownloadSurvey: () => void;
  onDownloadInterview: () => void;
  onUploadSurvey: (files: FileList | null) => void;
  onUploadInterview: (files: FileList | null) => void;
  onUploadDocument: (files: FileList | null) => void;
  onStartAnalysis: () => void;
  onReview: (action: "approve" | "reject", feedback?: string) => Promise<void>;
  reworking: boolean;
}) {
  const [reviewFeedback, setReviewFeedback] = useState("");
  const [showRejectInput, setShowRejectInput] = useState(false);
  const [reviewing, setReviewing] = useState(false);

  return (
    <div className="min-h-[calc(100vh-4rem)]">
      <div className="relative overflow-auto bg-[radial-gradient(#d8deeb_1px,transparent_1px)] [background-size:18px_18px] p-8">
        <div className="mt-8 min-w-[920px]">
          <FlowCanvas traces={traces} />
          {task?.status === "pending_review" && !reworking && (
            <div className="mb-4 border border-amber-200 bg-amber-50 px-5 py-4 shadow-sm">
              <div className="flex items-center justify-between">
                <div>
                  <p className="font-bold text-amber-900">报告待审核</p>
                  <p className="mt-1 text-sm text-amber-700">报告生成完成，请审核后决定是否发布或打回修改。</p>
                </div>
                <div className="flex items-center gap-3">
                  {!showRejectInput ? (
                    <>
                      <button disabled={reviewing} onClick={async () => { setReviewing(true); await onReview("approve"); setReviewing(false); }} className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-emerald-700 px-4 text-sm font-bold text-white hover:bg-emerald-800 disabled:bg-slate-300">
                        <CheckCircle2 size={16} />
                        {reviewing ? "提交中..." : "通过"}
                      </button>
                      <button disabled={reviewing} onClick={() => setShowRejectInput(true)} className="inline-flex h-9 items-center gap-1.5 rounded-sm border border-red-300 bg-white px-4 text-sm font-bold text-red-700 hover:bg-red-50 disabled:text-slate-300">
                        打回
                      </button>
                    </>
                  ) : (
                    <>
                      <textarea value={reviewFeedback} onChange={(e) => setReviewFeedback(e.target.value)} placeholder="输入修改意见（选填）..." className="h-20 w-72 resize-none rounded-sm border border-slate-300 p-2 text-sm" />
                      <button disabled={reviewing} onClick={async () => { setReviewing(true); await onReview("reject", reviewFeedback); setReviewing(false); setShowRejectInput(false); setReviewFeedback(""); }} className="inline-flex h-9 items-center gap-1.5 rounded-sm bg-red-700 px-4 text-sm font-bold text-white hover:bg-red-800 disabled:bg-slate-300">
                        {reviewing ? "提交中..." : "确认打回"}
                      </button>
                      <button disabled={reviewing} onClick={() => { setShowRejectInput(false); setReviewFeedback(""); }} className="inline-flex h-9 items-center rounded-sm border border-slate-300 bg-white px-3 text-sm text-slate-600 hover:bg-slate-50 disabled:text-slate-300">
                        取消
                      </button>
                    </>
                  )}
                </div>
              </div>
            </div>
          )}
          {task?.status === "pending_review" && reworking && (
            <div className="mb-4 border border-blue-200 bg-blue-50 px-5 py-4 shadow-sm">
              <div className="flex items-center gap-3">
                <div className="h-4 w-4 animate-spin rounded-full border-2 border-blue-600 border-t-transparent" />
                <div>
                  <p className="font-bold text-blue-900">报告改写中…</p>
                  <p className="mt-1 text-sm text-blue-700">正在根据审核意见修改报告，完成后将再次进入待审核状态。</p>
                </div>
              </div>
            </div>
          )}
          {uploadNotice && (
            <div className="mb-4 border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-semibold text-emerald-800">
              {uploadNotice}
            </div>
          )}
          {task && survey.questions.length > 0 && (
            <OnlineSurveyPanel taskId={task.id} responseCount={surveyResponses.length} />
          )}
          {task && interview.guide.length > 0 && (
            <OnlineInterviewPanel taskId={task.id} sessionCount={interviewSessions.length} />
          )}
          <div className="mt-10 grid grid-cols-3 gap-4">
            <ActionPanel title="问卷设计" count={survey.questions.length} qa={survey.qa} onDownload={onDownloadSurvey} uploadLabel="上传结果" accept=".csv,.xlsx" onUpload={onUploadSurvey} />
            <ActionPanel title="访谈提纲" count={interview.guide.length} qa={interview.qa} onDownload={onDownloadInterview} uploadLabel="上传记录" accept=".txt,.md,.docx" onUpload={onUploadInterview} />
            <div className="border border-slate-200 bg-white p-4 shadow-sm">
              <div className="flex items-center justify-between">
                <p className="font-bold">分析入口</p>
                <span className="rounded bg-emerald-50 px-2 py-1 text-xs font-bold text-emerald-700">{evidences.length} Evidence</span>
              </div>
              <p className="mt-3 text-sm leading-6 text-slate-600">先上传所有问卷、访谈和补充资料；确认资料齐全后，再手动启动 Evidence → Knowledge → Claims → Report。</p>
              <div className="mt-4 flex gap-2">
                <FileUpload label="补充资料" accept=".txt,.md,.docx,.csv,.xlsx" onChange={onUploadDocument} />
                <button disabled={!task || !evidences.length} onClick={onStartAnalysis} className="inline-flex h-9 items-center gap-2 rounded-sm bg-blue-800 px-3 text-sm font-bold text-white disabled:bg-slate-300">
                  <SendHorizontal size={15} />
                  开始分析
                </button>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function KnowledgeBase({
  task,
  researchPlan,
  survey,
  interview,
  evidences,
  knowledge,
  claims,
}: {
  task?: Task;
  researchPlan: Record<string, unknown>;
  survey: { questions: SurveyQuestion[]; qa?: QA };
  interview: { guide: InterviewQuestion[]; qa?: QA };
  evidences: Evidence[];
  knowledge: Knowledge[];
  claims: Claim[];
}) {
  return (
    <div className="min-h-[calc(100vh-4rem)] bg-[radial-gradient(#d8deeb_1px,transparent_1px)] [background-size:18px_18px] px-7 py-6">
      <div className="mb-6 flex items-center justify-between">
        <h2 className="text-2xl font-black">知识库视图 (Knowledge Base Schema)</h2>
      </div>
      <div className="mb-6 flex gap-4 border border-slate-200 bg-white p-4 shadow-sm">
        <FilterPill label="竞品" value={task?.competitors.join(" / ") || "全部"} />
        <FilterPill label="任务" value={task ? `${task.target_product} 调研` : "未选择"} />
      </div>
      <div className="grid grid-cols-[minmax(0,1fr)_320px] gap-6">
        <section className="border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 bg-blue-50/60 px-5 py-4">
            <h3 className="flex items-center gap-2 text-xl font-bold">
              <GitBranch size={20} className="text-blue-700" />
              调研知识树 (Research Tree)
            </h3>
          </div>
          <div className="grid gap-5 p-6">
            <SchemaCard title="调研计划" meta="Planner Output" body={JSON.stringify(researchPlan, null, 2)} color="blue" />
            <SchemaCard title="问卷设计" meta={`${survey.questions.length} questions`} body={survey.questions.map((q) => `${q.question_id}. ${q.question}`).join("\n")} color="violet" />
            <SchemaCard title="访谈提纲" meta={`${interview.guide.length} guide items`} body={interview.guide.map((q) => `${q.question_id}. ${q.question}`).join("\n")} color="emerald" />
            <SchemaCard title="分析结论" meta={`${claims.length} claims`} body={claims.map((c) => `${c.claim_id}: ${c.claim} [${c.evidence_ids.join(", ")}]`).join("\n")} color="slate" />
          </div>
        </section>
        <aside className="grid gap-5">
          <SchemaSide title="结构化知识" items={knowledge.slice(0, 6).map((k) => ({ title: k.knowledge_type, sub: k.competitor || "global" }))} />
        </aside>
      </div>
    </div>
  );
}

function EvidencePage({ evidences }: { evidences: Evidence[] }) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  function toggleExpand(id: string) { setExpanded((prev) => { const n = new Set(prev); if (n.has(id)) n.delete(id); else n.add(id); return n; }); }
  return (
    <div className="min-h-[calc(100vh-4rem)] bg-[radial-gradient(#d8deeb_1px,transparent_1px)] [background-size:18px_18px] px-7 py-6">
      <div className="mb-6">
        <h2 className="text-2xl font-black">Evidence Store</h2>
        <p className="mt-1 text-sm text-slate-500">共 {evidences.length} 条证据记录</p>
      </div>
      <div className="border border-slate-200 bg-white p-6 shadow-sm">
        <div className="grid max-h-[65vh] gap-3 overflow-y-auto pr-1">
          {evidences.length ? evidences.map((evidence) => {
            const isExpanded = expanded.has(evidence.source_id);
            return (
            <div id={evidenceDomId(evidence.source_id)} key={evidence.source_id} className="scroll-mt-6 border border-slate-200 p-3 transition">
              <div className="flex items-center justify-between gap-2">
                <p className="font-mono text-xs font-bold text-blue-700">[{evidence.source_id}]</p>
                <span className="rounded bg-slate-100 px-2 py-1 text-[11px] font-semibold text-slate-500">{evidence.credibility}</span>
              </div>
              <p className="mt-2 text-sm font-bold text-slate-700">{evidence.title || evidence.dimension}</p>
              <p className="mt-1 text-xs text-slate-500">{evidence.competitor} · {evidence.source_type} · {evidence.dimension}</p>
              <p className={`mt-2 break-words ${isExpanded ? "" : "line-clamp-4"} text-xs leading-5 text-slate-600`}>{evidence.content_snippet || "(empty)"}</p>
              {evidence.content_snippet && evidence.content_snippet.length > 300 && (
                <button onClick={() => toggleExpand(evidence.source_id)} className="mt-1 text-[11px] font-semibold text-blue-600 hover:text-blue-800">
                  {isExpanded ? "收起" : "展开全部"}
                </button>
              )}
            </div>
            );
          }) : <p className="text-sm text-slate-500">暂无数据。</p>}
        </div>
      </div>
    </div>
  );
}

function ReportPage({
  task,
  evidences,
  report,
  onDownloadReport,
}: {
  task?: Task;
  evidences: Evidence[];
  report: Report | null;
  onDownloadReport: () => void;
}) {
  return (
    <div className="min-h-[calc(100vh-4rem)] bg-[radial-gradient(#d8deeb_1px,transparent_1px)] [background-size:18px_18px] px-7 py-6">
      <div className="mb-6 flex items-center justify-between">
        <div>
          <h2 className="text-2xl font-black">报告 (Report)</h2>
          <p className="mt-1 text-sm text-slate-500">{task ? `${task.target_product} · QA ${report?.qa_score ?? "未生成"}` : "请先选择任务"}</p>
        </div>
        <div className="flex gap-2">
          <button onClick={onDownloadReport} className="rounded-sm bg-blue-800 px-4 py-2 text-sm font-bold text-white">导出报告</button>
        </div>
      </div>
      <div className="border border-slate-200 bg-white p-6 shadow-sm">
        {report?.markdown_content ? (
          <ReportViewer markdown={report.markdown_content} evidences={evidences} />
        ) : (
          <p className="text-sm text-slate-500">报告还没有生成。请先上传问卷/访谈结果或补充资料，然后点击"开始分析"。</p>
        )}
      </div>
      {evidences.length > 0 && (
        <div className="mt-6">
          <h3 className="mb-3 text-lg font-bold">引用证据</h3>
          <EvidenceStore evidences={evidences} />
        </div>
      )}
    </div>
  );
}

function LogsView({ traces, qa, metrics }: { traces: Trace[]; qa: QA; metrics: Metrics | null }) {
  function typeStyle(type: string): { border: string; headerBg: string; badge: string } {
    switch (type) {
      case "handoff": return { border: "border-l-emerald-400", headerBg: "bg-emerald-50/60", badge: "bg-emerald-600" };
      case "action": return { border: "border-l-amber-400", headerBg: "bg-amber-50/60", badge: "bg-amber-600" };
      case "tool_call": return { border: "border-l-violet-400", headerBg: "bg-violet-50/60", badge: "bg-violet-600" };
      case "thought": return { border: "border-l-slate-300", headerBg: "bg-slate-50/60", badge: "bg-slate-500" };
      default: return { border: "border-l-blue-400", headerBg: "bg-blue-50/60", badge: "bg-blue-600" };
    }
  }

  function toAgent(o: Record<string, unknown>): string {
    const route = o.route as string | undefined;
    const action = o.action as Record<string, unknown> | undefined;
    if (route) return route;
    if (action?.target) return String(action.target);
    const content = o.content as string | undefined;
    if (content) {
      const match = content.match(/->\s*(\S+?)[：:→\s]/);
      if (match) return match[1];
    }
    return "";
  }

  function toolCallSummary(o: Record<string, unknown>): string {
    const tt = o.tool_trace as Record<string, unknown> | undefined;
    if (!tt) return "";
    const name = String(tt.tool_name || tt.tool || "llm_call");
    const ms = Math.round(Number(tt.latency_ms || 0));
    const tokens = tt.token_input ? `${tt.token_input}→${tt.token_output} tok` : "";
    const status = String(tt.status || "success");
    return `${name} · ${ms}ms${tokens ? ` · ${tokens}` : ""} · ${status}`;
  }

  return (
    <div className="flex h-[calc(100vh-4rem)] flex-col px-7 py-4">
      <div className="min-h-0 flex-1 grid grid-cols-1 gap-4">
        <div className="flex min-h-0 flex-col border border-slate-200 bg-white shadow-sm">
          <h3 className="flex-none border-b border-slate-100 bg-slate-50 px-4 py-3 font-bold">Agent Messages</h3>
          <div className="min-h-0 flex-1 overflow-auto p-4 pt-3">
            <div className="grid gap-2">
              {traces.length ? [...traces].reverse().map((trace, index) => {
                const o = trace.output_json || {};
                const type = (o.type as string) || "";
                const ts = typeStyle(type);
                const targetAgent = toAgent(o);
                return (
                <article key={`${trace.created_at}-${index}`} className={`border border-l-4 ${ts.border} border-slate-200`}>
                  <header className={`flex items-center justify-between border-b border-slate-100 ${ts.headerBg} px-3 py-2`}>
                    <div className="flex items-center gap-2 min-w-0">
                      <span className="font-mono text-xs text-slate-500 shrink-0">{formatTraceTime(trace.created_at)}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[11px] font-bold text-white shrink-0 ${ts.badge}`}>{trace.agent_name}</span>
                      {targetAgent && <><span className="text-[11px] text-slate-400 shrink-0">→</span><span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold text-white shrink-0 ${ts.badge}`}>{targetAgent}</span></>}
                      <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold text-white shrink-0 ${ts.badge}`}>{type || "?"}</span>
                    </div>
                    <span className="text-[11px] font-semibold text-slate-500 shrink-0">trc-{traces.length - index}</span>
                  </header>
                  <div className="max-h-48 overflow-auto">
                    <div className="p-3">
                      {type === "tool_call" && o.tool_trace && (
                        <p className="mb-2 text-xs font-medium text-violet-700">{toolCallSummary(o)}</p>
                      )}
                      <pre className="whitespace-pre-wrap text-sm leading-5 text-slate-700">{JSON.stringify(o, null, 2)}</pre>
                    </div>
                  </div>
                </article>
                );
              }) : <p className="text-sm text-slate-500">暂无调度记录。</p>}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}

function NewAnalysisModal(props: {
  mode: Mode;
  setMode: (mode: Mode) => void;
  targetProduct: string;
  setTargetProduct: (value: string) => void;
  competitors: string;
  setCompetitors: (value: string) => void;
  industry: string;
  setIndustry: (value: string) => void;
  goal: string;
  setGoal: (value: string) => void;
  creating: boolean;
  onSubmit: (event: FormEvent) => void;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-slate-950/35 px-4">
      <form onSubmit={props.onSubmit} className="w-full max-w-2xl border border-slate-200 bg-white p-6 shadow-2xl">
        <div className="mb-5 flex items-start justify-between">
          <div>
            <h2 className="text-2xl font-black">添加竞品分析任务</h2>
            <p className="mt-1 text-sm text-slate-500">每个任务独立保存问卷、访谈、证据、报告和 Agent 日志，不会互相干扰。</p>
          </div>
          <button type="button" onClick={props.onClose} className="text-slate-400 hover:text-slate-700">关闭</button>
        </div>
        <div className="grid gap-4">
          <div className="grid grid-cols-2 overflow-hidden rounded-sm border border-slate-300">
            <button type="button" onClick={() => props.setMode("product_manager")} className={`h-10 text-sm font-semibold ${props.mode === "product_manager" ? "bg-blue-800 text-white" : "bg-white text-slate-600"}`}>产品经理模式</button>
            <button type="button" onClick={() => props.setMode("founder")} className={`h-10 text-sm font-semibold ${props.mode === "founder" ? "bg-blue-800 text-white" : "bg-white text-slate-600"}`}>创业者模式</button>
          </div>
          <Field label="调研需求">
            <textarea className="input min-h-24 resize-y" value={props.goal} onChange={(event) => props.setGoal(event.target.value)} />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field label="目标产品 / 产品名称">
              <input className="input" value={props.targetProduct} onChange={(event) => props.setTargetProduct(event.target.value)} />
            </Field>
            <Field label="行业">
              <input className="input" value={props.industry} onChange={(event) => props.setIndustry(event.target.value)} />
            </Field>
          </div>
          <Field label="竞品 / 替代方案">
            <input className="input" value={props.competitors} onChange={(event) => props.setCompetitors(event.target.value)} />
          </Field>
          <button className="inline-flex h-11 items-center justify-center gap-2 rounded-sm bg-blue-800 text-sm font-bold text-white hover:bg-blue-900" disabled={props.creating}>
            {props.creating ? <Loader2 className="animate-spin" size={17} /> : <Plus size={18} />}
            添加竞品分析任务
          </button>
        </div>
      </form>
    </div>
  );
}

function FlowCanvas({ traces }: { traces: Trace[] }) {
  const pipeline = useMemo(() => {
    type NodeState = { status: "pending" | "running" | "done" | "failed"; score?: number; retries: number; qaHistory: number[] };

    const stages: Array<{ id: string; label: string; phase: "design" | "analysis" }> = [
      { id: "planner", label: "调研规划", phase: "design" },
      { id: "survey", label: "问卷生成", phase: "design" },
      { id: "interview", label: "访谈生成", phase: "design" },
      { id: "web_discovery", label: "网络资料收集", phase: "design" },
      { id: "evidence", label: "证据归一化", phase: "analysis" },
      { id: "clue", label: "线索抽取", phase: "analysis" },
      { id: "dimension", label: "维度聚合", phase: "analysis" },
      { id: "knowledge", label: "知识结构化", phase: "analysis" },
      { id: "claim", label: "结论生成", phase: "analysis" },
      { id: "verify", label: "结论验证", phase: "analysis" },
      { id: "report", label: "报告生成", phase: "analysis" },
    ];

    const stageFieldToId: Record<string, string> = {
      planner: "planner",
      survey_generation: "survey",
      interview_generation: "interview",
      web_discovery: "web_discovery",
      evidence_normalization: "evidence",
      clue_snapshot: "clue",
      dimension_reduce: "dimension",
      knowledge_structuring: "knowledge",
      claim_generation: "claim",
      claim_verification: "verify",
      report_generation: "report",
    };

    const state: Record<string, NodeState> = {};
    for (const s of stages) state[s.id] = { status: "pending", retries: 0, qaHistory: [] };

    const filtered = traces.filter((t) => {
      const type = t.output_json?.type;
      return type && !["thought", "tool_call"].includes(type) && t.agent_name !== "orchestrator";
    });

    let runningIdx = -1;

    for (const trace of filtered) {
      const agent = trace.agent_name;
      const o = trace.output_json!;
      const content = o.content || "";

      if (agent === "qa" && o.type === "output") {
        let stageId: string | undefined;

        if (o.stage && stageFieldToId[o.stage]) {
          stageId = stageFieldToId[o.stage];
        } else {
          for (const [field, id] of Object.entries(stageFieldToId)) {
            if (content.includes(field)) { stageId = id; break; }
          }
        }
        if (!stageId && runningIdx >= 0) stageId = stages[runningIdx].id;
        if (!stageId) continue;

        const score = content.match(/得分\s*(\d+)/);
        if (score) {
          state[stageId].score = parseInt(score[1]);
          state[stageId].qaHistory.push(parseInt(score[1]));
        }

        if (content.includes("跳过")) {
          state[stageId].status = "done";
        } else if (content.includes("通过")) {
          if (state[stageId].status === "failed") state[stageId].status = "running";
        } else {
          state[stageId].status = "failed";
          state[stageId].retries++;
        }
        continue;
      }

      let stageId: string | undefined;
      if (o.stage && stageFieldToId[o.stage]) {
        stageId = stageFieldToId[o.stage];
      } else if (agent === "planner") {
        stageId = "planner";
      } else if (agent === "writer") {
        stageId = "report";
      }
      if (!stageId) continue;

      const idx = stages.findIndex((s) => s.id === stageId);
      if (idx < 0) continue;

      for (let i = 0; i < idx; i++) {
        const sid = stages[i].id;
        if (state[sid].status !== "done") state[sid].status = "done";
      }
      state[stageId].status = "running";
      runningIdx = idx;
    }

    const hasFinish = (() => {
      const lastRunningCreatedAt = filtered.length > 0 ? filtered[filtered.length - 1].created_at : null;
      if (!lastRunningCreatedAt) return false;
      return traces.some((t) => {
        const type = t.output_json?.type;
        const content = t.output_json?.content || "";
        return (type === "finish" || (t.agent_name === "orchestrator" && type === "action" && content.includes("终态")))
          && (t.created_at || "") >= lastRunningCreatedAt;
      });
    })();
    if (hasFinish && runningIdx >= 0) state[stages[runningIdx].id].status = "done";

    return { stages, state };
  }, [traces]);

  function nodeStyle(n: { status: string }) {
    if (n.status === "done") return "bg-emerald-50 border-emerald-400 text-emerald-800";
    if (n.status === "running") return "bg-amber-50 border-amber-400 text-amber-800 ring-2 ring-amber-200/70 animate-pulse";
    if (n.status === "failed") return "bg-red-50 border-red-400 text-red-800";
    return "bg-slate-50 border-slate-200 text-slate-400";
  }

  function renderPhase(phase: "design" | "analysis") {
    const items = pipeline.stages.filter((s) => s.phase === phase);
    return (
      <div className="flex items-center gap-0">
        {items.map((s, i) => {
          const n = pipeline.state[s.id];
          return (
            <div key={s.id} className="flex items-center">
              <div className={`flex flex-col items-center justify-center rounded-sm border px-4 py-3 text-center text-sm font-semibold min-w-[106px] shadow-sm transition ${nodeStyle(n)}`}>
                <span>{s.label}</span>
                <div className="mt-1 flex items-center gap-1.5 min-h-[18px]">
                  {n.status === "pending" && <span className="text-[10px] text-slate-300">——</span>}
                  {n.status === "running" && <Loader2 className="animate-spin" size={14} />}
                  {n.status === "done" && n.score === undefined && <span className="text-[11px] font-bold text-emerald-600">✓ 完成</span>}
                  {n.score !== undefined && (
                    <span className={`text-[11px] font-bold ${n.score >= 70 ? "text-emerald-700" : "text-red-600"}`}>
                      {n.score}分
                    </span>
                  )}
                </div>
                {n.retries > 0 && (
                  <span className="mt-0.5 text-[10px] font-bold text-amber-600">⟳ ×{n.retries}</span>
                )}
                {n.qaHistory.length > 1 && (
                  <div className="mt-1 flex gap-0.5">
                    {n.qaHistory.map((v, j) => (
                      <span key={`${s.id}-qa-${j}`} className={`inline-block h-1.5 w-3 rounded-sm ${v >= 70 ? "bg-emerald-300" : "bg-red-300"}`} />
                    ))}
                  </div>
                )}
              </div>
              {i < items.length - 1 && <Arrow />}
            </div>
          );
        })}
      </div>
    );
  }

  return (
    <div className="space-y-6 py-2">
      <div>
        <div className="mb-3 text-[11px] font-bold uppercase tracking-widest text-slate-400">Design Phase</div>
        {renderPhase("design")}
      </div>
      <div>
        <div className="mb-3 text-[11px] font-bold uppercase tracking-widest text-slate-400">Analysis Phase</div>
        <div className="overflow-x-auto pb-2">
          <div className="min-w-fit">{renderPhase("analysis")}</div>
        </div>
      </div>
    </div>
  );
}

function Arrow() {
  return (
    <svg className="mx-0.5 h-5 w-6 flex-shrink-0 text-slate-300" viewBox="0 0 24 20" fill="none">
      <path d="M2 10h17m-5-5 5 5-5 5" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

function ActionPanel({ title, count, qa, onDownload, uploadLabel, accept, onUpload }: { title: string; count: number; qa?: QA; onDownload: () => void; uploadLabel: string; accept: string; onUpload: (files: FileList | null) => void }) {
  return (
    <div className="border border-slate-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between">
        <p className="font-bold">{title}</p>
        <span className="rounded bg-blue-50 px-2 py-1 text-xs font-bold text-blue-700">{count} items</span>
      </div>
      <p className="mt-2 text-sm text-slate-500">QA {qa?.score ?? 0} · {qa?.passed ? "通过" : "待复核"}</p>
      <div className="mt-4 flex gap-2">
        <button disabled={!count} onClick={onDownload} className="inline-flex h-9 items-center gap-2 rounded-sm border border-slate-200 px-3 text-sm font-semibold disabled:text-slate-300">
          <Download size={15} />
          下载
        </button>
        <FileUpload label={uploadLabel} accept={accept} onChange={onUpload} />
      </div>
    </div>
  );
}

function OnlineSurveyPanel({ taskId, responseCount }: { taskId: string; responseCount: number }) {
  const surveyUrl = `${window.location.origin}/survey/${taskId}`;
  async function copyLink() {
    await navigator.clipboard.writeText(surveyUrl);
  }
  return (
    <div className="mb-4 border border-blue-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="font-bold text-slate-900">在线问卷采集</p>
          <p className="mt-1 text-sm text-slate-500">把链接发给受访者，提交后会直接进入 Evidence Store，无需上传 CSV。</p>
        </div>
        <span className="rounded bg-emerald-50 px-3 py-2 text-sm font-bold text-emerald-700">已收集 {responseCount} 份</span>
      </div>
      <div className="mt-3 flex gap-2">
        <input readOnly value={surveyUrl} className="h-10 min-w-0 flex-1 rounded-sm border border-slate-200 bg-slate-50 px-3 text-sm text-slate-600" />
        <button onClick={copyLink} className="h-10 rounded-sm bg-blue-800 px-4 text-sm font-bold text-white hover:bg-blue-900">复制链接</button>
        <a href={surveyUrl} target="_blank" className="inline-flex h-10 items-center rounded-sm border border-slate-200 px-4 text-sm font-bold text-slate-700 hover:bg-slate-50">打开</a>
      </div>
    </div>
  );
}

function OnlineInterviewPanel({ taskId, sessionCount }: { taskId: string; sessionCount: number }) {
  const interviewUrl = `${window.location.origin}/interview/${taskId}`;
  async function copyLink() {
    await navigator.clipboard.writeText(interviewUrl);
  }
  return (
    <div className="mb-4 border border-violet-200 bg-white p-4 shadow-sm">
      <div className="flex items-center justify-between gap-4">
        <div>
          <p className="font-bold text-slate-900">AI 在线访谈</p>
          <p className="mt-1 text-sm text-slate-500">把链接发给受访者，AI 会按访谈提纲对话追问，结束后自动沉淀为 Evidence。</p>
        </div>
        <span className="rounded bg-violet-50 px-3 py-2 text-sm font-bold text-violet-700">访谈 {sessionCount} 场</span>
      </div>
      <div className="mt-3 flex gap-2">
        <input readOnly value={interviewUrl} className="h-10 min-w-0 flex-1 rounded-sm border border-slate-200 bg-slate-50 px-3 text-sm text-slate-600" />
        <button onClick={copyLink} className="h-10 rounded-sm bg-violet-700 px-4 text-sm font-bold text-white hover:bg-violet-800">复制链接</button>
        <a href={interviewUrl} target="_blank" className="inline-flex h-10 items-center rounded-sm border border-slate-200 px-4 text-sm font-bold text-slate-700 hover:bg-slate-50">打开</a>
      </div>
    </div>
  );
}

function FileUpload({ label, accept, onChange }: { label: string; accept: string; onChange: (files: FileList | null) => void }) {
  return (
    <label className="relative inline-flex h-9 cursor-pointer items-center gap-2 overflow-hidden rounded-sm border border-slate-200 bg-white px-3 text-sm font-semibold hover:bg-slate-50">
      <Upload size={15} />
      {label}
      <input className="absolute inset-0 cursor-pointer opacity-0" type="file" multiple accept={accept} onChange={(event) => onChange(event.target.files)} />
    </label>
  );
}

function MetricCard({ label, value, icon, accent, note }: { label: string; value: ReactNode; icon: ReactNode; accent: "blue" | "violet" | "green"; note: string }) {
  const color = {
    blue: "bg-blue-100 text-blue-700",
    violet: "bg-violet-100 text-violet-700",
    green: "bg-emerald-100 text-emerald-700",
  }[accent];
  return (
    <div className="flex items-center justify-between border border-slate-200 bg-white p-6 shadow-sm">
      <div>
        <p className="text-sm font-bold text-slate-600">{label}</p>
        <p className="mt-2 text-3xl font-black text-blue-950">{value}</p>
        <p className="mt-3 text-sm text-emerald-700">{note}</p>
      </div>
      <div className={`grid h-14 w-14 place-items-center rounded-xl ${color}`}>{icon}</div>
    </div>
  );
}

function MessageCard({ trace, active }: { trace: Trace; active: boolean }) {
  return (
    <article className={`border p-3 text-sm shadow-sm ${active ? "border-blue-500 bg-blue-50" : "border-slate-200 bg-white"}`}>
      <header className="flex items-center justify-between text-xs font-bold text-slate-500">
        <span>[{formatTraceTime(trace.created_at)}] {trace.agent_name}</span>
        <span>{active ? "Processing" : trace.status}</span>
      </header>
      <p className="mt-3 whitespace-pre-wrap leading-6 text-slate-700">{trace.output_json.content || JSON.stringify(trace.output_json)}</p>
    </article>
  );
}


function SchemaCard({ title, meta, body, color }: { title: string; meta: string; body: string; color: "blue" | "violet" | "emerald" | "slate" }) {
  const colorClass = {
    blue: "border-blue-700",
    violet: "border-violet-500",
    emerald: "border-emerald-700",
    slate: "border-slate-500",
  }[color];
  return (
    <div className={`border-l-4 ${colorClass} border-y border-r border-slate-200 bg-white p-4`}>
      <div className="flex items-center justify-between">
        <h4 className="font-bold">{title}</h4>
        <span className="rounded bg-slate-100 px-2 py-1 text-xs text-slate-500">{meta}</span>
      </div>
      <pre className="mt-3 max-h-48 overflow-auto whitespace-pre-wrap text-sm leading-6 text-slate-600">{body || "暂无数据"}</pre>
    </div>
  );
}

function SchemaSide({ title, items }: { title: string; items: Array<{ title: string; sub: string }> }) {
  return (
    <div className="border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="mb-4 font-bold">{title}</h3>
      <div className="grid gap-3">
        {items.length ? items.map((item, index) => (
          <div key={`${item.title}-${index}`} className="border border-slate-200 p-3">
            <p className="text-sm font-bold text-slate-700">{item.title}</p>
            <p className="mt-1 text-xs text-slate-500">{item.sub}</p>
          </div>
        )) : <p className="text-sm text-slate-500">暂无数据。</p>}
      </div>
    </div>
  );
}

function ReportViewer({ markdown, evidences, compact = false }: { markdown: string; evidences: Evidence[]; compact?: boolean }) {
  const evidenceIds = new Set(evidences.map((evidence) => evidence.source_id));
  const lines = markdown.split("\n");
  return (
    <div className={`${compact ? "max-h-72" : "max-h-[520px]"} overflow-auto whitespace-pre-wrap text-sm leading-7 text-slate-700`}>
      {lines.map((line, lineIndex) => {
        const parts = line.split(/(\[[^\]]+\])/g);
        return (
          <div key={lineIndex} className={line.startsWith("#") ? "font-bold text-slate-900" : ""}>
            {parts.map((part, partIndex) => {
              const match = part.match(/^\[([^\]]+)\]$/);
              const sourceId = match?.[1] ?? "";
              if (sourceId && evidenceIds.has(sourceId)) {
                return (
                  <button
                    key={`${lineIndex}-${partIndex}`}
                    onClick={() => jumpToEvidence(sourceId)}
                    className="mx-0.5 rounded bg-blue-50 px-1.5 py-0.5 font-mono text-xs font-bold text-blue-700 hover:bg-blue-100"
                  >
                    [{sourceId}]
                  </button>
                );
              }
              return <span key={`${lineIndex}-${partIndex}`}>{part}</span>;
            })}
          </div>
        );
      })}
    </div>
  );
}

function EvidenceStore({ evidences }: { evidences: Evidence[] }) {
  const [expanded, setExpanded] = useState<Set<string>>(new Set());
  function toggleExpand(id: string) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id); else next.add(id);
      return next;
    });
  }
  return (
    <div className="border border-slate-200 bg-white p-4 shadow-sm">
      <h3 className="mb-4 font-bold">Evidence Store</h3>
      <div className="grid max-h-[460px] gap-3 overflow-y-auto pr-1">
        {evidences.length ? evidences.map((evidence) => {
          const isExpanded = expanded.has(evidence.source_id);
          return (
          <div id={evidenceDomId(evidence.source_id)} key={evidence.source_id} className="scroll-mt-6 border border-slate-200 p-3 transition">
            <div className="flex items-center justify-between gap-2">
              <p className="font-mono text-xs font-bold text-blue-700">[{evidence.source_id}]</p>
              <span className="rounded bg-slate-100 px-2 py-1 text-[11px] font-semibold text-slate-500">{evidence.credibility}</span>
            </div>
            <p className="mt-2 text-sm font-bold text-slate-700">{evidence.title || evidence.dimension}</p>
            <p className="mt-1 text-xs text-slate-500">{evidence.competitor} · {evidence.source_type} · {evidence.dimension}</p>
            <p className={`mt-2 break-words ${isExpanded ? "" : "line-clamp-4"} text-xs leading-5 text-slate-600`}>
              {evidence.content_snippet || "(empty)"}
            </p>
            {evidence.content_snippet && evidence.content_snippet.length > 300 && (
              <button
                onClick={() => toggleExpand(evidence.source_id)}
                className="mt-1 text-[11px] font-semibold text-blue-600 hover:text-blue-800"
              >
                {isExpanded ? "收起" : "展开全部"}
              </button>
            )}
          </div>
          );
        }) : <p className="text-sm text-slate-500">暂无数据。</p>}
      </div>
    </div>
  );
}


function FilterPill({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex items-center gap-3 text-sm">
      <span className="font-semibold text-slate-600">{label}:</span>
      <span className="rounded border border-slate-200 bg-slate-50 px-3 py-2 text-slate-700">{value}</span>
    </div>
  );
}

function MetricMini({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="border border-slate-200 bg-slate-50 p-3">
      <p className="text-xs text-slate-500">{label}</p>
      <p className="mt-1 text-lg font-black">{value}</p>
    </div>
  );
}

function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="grid gap-1.5 text-sm font-semibold text-slate-700">
      {label}
      {children}
    </label>
  );
}


function PublicSurveyPage({ taskId }: { taskId: string }) {
  const [loading, setLoading] = useState(true);
  const [submitted, setSubmitted] = useState(false);
  const [error, setError] = useState("");
  const [task, setTask] = useState<Task | null>(null);
  const [questions, setQuestions] = useState<SurveyQuestion[]>([]);
  const [respondentName, setRespondentName] = useState("");
  const [respondentContact, setRespondentContact] = useState("");
  const [answers, setAnswers] = useState<Record<string, unknown>>({});

  useEffect(() => {
    async function loadSurvey() {
      setLoading(true);
      setError("");
      try {
        const { data } = await axios.get<{ task: Task; questions: SurveyQuestion[] }>(`${API_BASE}/api/tasks/${taskId}/survey/public`);
        setTask(data.task);
        setQuestions(data.questions);
      } catch (err) {
        setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
      } finally {
        setLoading(false);
      }
    }
    loadSurvey();
  }, [taskId]);

  function updateAnswer(question: SurveyQuestion, value: string, checked = true) {
    setAnswers((current) => {
      if (question.question_type !== "multiple_choice") return { ...current, [question.question_id]: value };
      const existing = Array.isArray(current[question.question_id]) ? current[question.question_id] as string[] : [];
      const next = checked ? Array.from(new Set([...existing, value])) : existing.filter((item) => item !== value);
      return { ...current, [question.question_id]: next };
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      await axios.post(`${API_BASE}/api/tasks/${taskId}/survey/responses`, {
        respondent_name: respondentName.trim() || "匿名用户",
        respondent_contact: respondentContact.trim(),
        answers,
      });
      setSubmitted(true);
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  if (loading) {
    return <main className="grid min-h-screen place-items-center bg-slate-50 text-slate-600">正在加载问卷...</main>;
  }

  if (submitted) {
    return (
      <main className="grid min-h-screen place-items-center bg-slate-50 px-4">
        <section className="w-full max-w-xl border border-emerald-200 bg-white p-8 text-center shadow-sm">
          <CheckCircle2 className="mx-auto text-emerald-600" size={44} />
          <h1 className="mt-4 text-2xl font-black text-slate-900">提交成功</h1>
          <p className="mt-3 text-sm leading-6 text-slate-500">感谢你的反馈，答卷已直接进入竞品分析任务的 Evidence Store。</p>
        </section>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-8 text-slate-900">
      <form onSubmit={submit} className="mx-auto max-w-3xl">
        <header className="border border-slate-200 bg-white p-6 shadow-sm">
          <p className="text-sm font-bold text-blue-700">CompeteX-Agent 在线问卷</p>
          <h1 className="mt-2 text-3xl font-black">{task?.target_product ?? "竞品分析"} 调研问卷</h1>
          <p className="mt-3 text-sm leading-6 text-slate-500">{task?.analysis_goal}</p>
          <div className="mt-4 grid grid-cols-2 gap-3">
            <input className="input" value={respondentName} onChange={(event) => setRespondentName(event.target.value)} placeholder="你的称呼（可匿名）" />
            <input className="input" value={respondentContact} onChange={(event) => setRespondentContact(event.target.value)} placeholder="联系方式（选填）" />
          </div>
        </header>

        {error && <div className="mt-4 border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}

        <div className="mt-5 grid gap-4">
          {questions.map((question, index) => {
            const options = question.options?.length ? question.options : question.question_type === "boolean" ? ["是", "否", "不确定"] : question.question_type === "rating" ? ["1", "2", "3", "4", "5"] : [];
            return (
              <section key={question.question_id} className="border border-slate-200 bg-white p-5 shadow-sm">
                <div className="flex gap-3">
                  <span className="grid h-8 w-8 flex-none place-items-center rounded-sm bg-blue-800 text-sm font-bold text-white">{index + 1}</span>
                  <div className="min-w-0 flex-1">
                    <h2 className="font-bold leading-6">{question.question}</h2>
                    <p className="mt-1 text-xs text-slate-500">{question.question_type} · {question.dimension}</p>
                    <div className="mt-4 grid gap-2">
                      {question.question_type === "text" ? (
                        <textarea className="input min-h-28 resize-y" onChange={(event) => updateAnswer(question, event.target.value)} />
                      ) : question.question_type === "multiple_choice" ? (
                        options.map((option) => (
                          <label key={option} className="flex min-h-10 items-center gap-2 border border-slate-200 px-3 text-sm hover:bg-slate-50">
                            <input type="checkbox" onChange={(event) => updateAnswer(question, option, event.target.checked)} />
                            {option}
                          </label>
                        ))
                      ) : (
                        options.map((option) => (
                          <label key={option} className="flex min-h-10 items-center gap-2 border border-slate-200 px-3 text-sm hover:bg-slate-50">
                            <input type="radio" name={question.question_id} onChange={() => updateAnswer(question, option)} />
                            {option}
                          </label>
                        ))
                      )}
                    </div>
                  </div>
                </div>
              </section>
            );
          })}
        </div>

        <div className="sticky bottom-0 mt-5 border border-slate-200 bg-white/95 p-4 text-right shadow-sm backdrop-blur">
          <button className="h-11 rounded-sm bg-blue-800 px-8 text-sm font-bold text-white hover:bg-blue-900">提交问卷</button>
        </div>
      </form>
    </main>
  );
}

function PublicInterviewPage({ taskId }: { taskId: string }) {
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [task, setTask] = useState<Task | null>(null);
  const [guide, setGuide] = useState<InterviewQuestion[]>([]);
  const [intervieweeName, setIntervieweeName] = useState("");
  const [intervieweeContact, setIntervieweeContact] = useState("");
  const [sessionId, setSessionId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [finished, setFinished] = useState(false);
  const [evidenceId, setEvidenceId] = useState("");

  useEffect(() => {
    async function loadInterview() {
      setLoading(true);
      setError("");
      try {
        const { data } = await axios.get<{ task: Task; guide: InterviewQuestion[] }>(`${API_BASE}/api/tasks/${taskId}/interview/public`);
        setTask(data.task);
        setGuide(data.guide);
      } catch (err) {
        setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
      } finally {
        setLoading(false);
      }
    }
    loadInterview();
  }, [taskId]);

  async function startSession(event: FormEvent) {
    event.preventDefault();
    setError("");
    try {
      const { data } = await axios.post(`${API_BASE}/api/tasks/${taskId}/interview/sessions`, {
        interviewee_name: intervieweeName.trim() || "匿名受访者",
        interviewee_contact: intervieweeContact.trim(),
      });
      setSessionId(data.session_id);
      setMessages([data.message]);
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    }
  }

  async function sendMessage(event: FormEvent) {
    event.preventDefault();
    const content = draft.trim();
    if (!content || !sessionId) return;
    setDraft("");
    setSending(true);
    setError("");
    try {
      setMessages((items) => [...items, { role: "user", content, created_at: new Date().toISOString() }]);
      const { data } = await axios.post<{ messages: ChatMessage[] }>(`${API_BASE}/api/tasks/${taskId}/interview/sessions/${sessionId}/messages`, { content });
      setMessages((items) => {
        const withoutOptimistic = items.filter((item, index) => !(index === items.length - 1 && item.role === "user" && item.content === content && !item.id));
        return [...withoutOptimistic, ...data.messages];
      });
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    } finally {
      setSending(false);
    }
  }

  async function finishSession() {
    if (!sessionId) return;
    setSending(true);
    setError("");
    try {
      const { data } = await axios.post(`${API_BASE}/api/tasks/${taskId}/interview/sessions/${sessionId}/finish`);
      setEvidenceId(data.source_id);
      setFinished(true);
    } catch (err) {
      setError(axios.isAxiosError(err) ? String(err.response?.data?.detail ?? err.message) : String(err));
    } finally {
      setSending(false);
    }
  }

  if (loading) return <main className="grid min-h-screen place-items-center bg-slate-50 text-slate-600">正在加载访谈...</main>;

  if (finished) {
    return (
      <main className="grid min-h-screen place-items-center bg-slate-50 px-4">
        <section className="w-full max-w-xl border border-emerald-200 bg-white p-8 text-center shadow-sm">
          <CheckCircle2 className="mx-auto text-emerald-600" size={44} />
          <h1 className="mt-4 text-2xl font-black text-slate-900">访谈已完成</h1>
          <p className="mt-3 text-sm leading-6 text-slate-500">本次访谈已自动整理为 Evidence：{evidenceId}</p>
        </section>
      </main>
    );
  }

  return (
    <main className="min-h-screen bg-slate-50 px-4 py-8 text-slate-900">
      <section className="mx-auto grid max-w-5xl grid-cols-[280px_minmax(0,1fr)] gap-5">
        <aside className="border border-slate-200 bg-white p-5 shadow-sm">
          <p className="text-sm font-bold text-violet-700">CompeteX-Agent AI 访谈</p>
          <h1 className="mt-2 text-2xl font-black">{task?.target_product ?? "竞品分析"} 用户访谈</h1>
          <p className="mt-3 text-sm leading-6 text-slate-500">{task?.analysis_goal}</p>
          <div className="mt-5">
            <p className="mb-2 text-sm font-bold">访谈提纲</p>
            <div className="grid gap-2">
              {guide.slice(0, 6).map((item, index) => (
                <div key={item.question_id ?? index} className="border border-slate-100 bg-slate-50 p-2 text-xs leading-5 text-slate-600">
                  {index + 1}. {item.question}
                </div>
              ))}
            </div>
          </div>
        </aside>

        <section className="border border-slate-200 bg-white shadow-sm">
          {!sessionId ? (
            <form onSubmit={startSession} className="p-6">
              <h2 className="text-xl font-black">开始访谈</h2>
              <p className="mt-2 text-sm text-slate-500">填写基础信息后，AI 会按提纲与你进行半结构化访谈。</p>
              {error && <div className="mt-4 border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
              <div className="mt-5 grid grid-cols-2 gap-4">
                <Field label="你的称呼">
                  <input className="input" value={intervieweeName} onChange={(event) => setIntervieweeName(event.target.value)} placeholder="可匿名" />
                </Field>
                <Field label="联系方式（选填）">
                  <input className="input" value={intervieweeContact} onChange={(event) => setIntervieweeContact(event.target.value)} />
                </Field>
              </div>
              <button className="mt-5 h-11 rounded-sm bg-violet-700 px-6 text-sm font-bold text-white hover:bg-violet-800">进入访谈</button>
            </form>
          ) : (
            <div className="flex h-[720px] flex-col">
              <header className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
                <div>
                  <p className="font-bold">AI 访谈进行中</p>
                  <p className="text-xs text-slate-500">一次只回答一个问题，回答越具体越有帮助。</p>
                </div>
                <button disabled={sending} onClick={finishSession} className="h-9 rounded-sm border border-slate-200 px-4 text-sm font-bold text-slate-700 hover:bg-slate-50 disabled:opacity-50">结束访谈</button>
              </header>
              {error && <div className="mx-5 mt-4 border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div>}
              <div className="min-h-0 flex-1 overflow-auto p-5">
                <div className="grid gap-3">
                  {messages.map((message, index) => (
                    <div key={`${message.created_at}-${index}`} className={`max-w-[82%] border p-3 text-sm leading-6 ${message.role === "user" ? "ml-auto border-blue-200 bg-blue-50" : "border-violet-100 bg-violet-50"}`}>
                      <p className="mb-1 text-xs font-bold text-slate-500">{message.role === "user" ? "你" : "AI 访谈 Agent"}</p>
                      {message.content}
                    </div>
                  ))}
                  {sending && <div className="w-fit border border-slate-200 bg-slate-50 p-3 text-sm text-slate-500">AI 正在整理追问...</div>}
                </div>
              </div>
              <form onSubmit={sendMessage} className="flex gap-2 border-t border-slate-200 p-4">
                <input className="input" value={draft} onChange={(event) => setDraft(event.target.value)} placeholder="输入你的回答..." disabled={sending} />
                <button disabled={sending || !draft.trim()} className="h-10 rounded-sm bg-violet-700 px-5 text-sm font-bold text-white hover:bg-violet-800 disabled:bg-slate-300">发送</button>
              </form>
            </div>
          )}
        </section>
      </section>
    </main>
  );
}

export default App;
