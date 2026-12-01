import { useEffect, useMemo, useRef, useState } from "react";

type ConvertType =
  | "pdf_to_docx"
  | "ppt_to_images"
  | "images_to_pptx"
  | "word_to_pdf"
  | "ppt_to_pdf"
  | "pdf_to_images"
  | "images_to_pdf";

type LocalFile = {
  id: string;
  file: File;
};

type Summary = {
  pages?: number;
  bytes?: number;
  previews?: string[];
  note?: string | null;
  long_image?: boolean;
  skipped_hidden?: number;
  mode?: string;
};

type Job = {
  id: string;
  type: ConvertType;
  status: "queued" | "running" | "succeeded" | "failed" | "expired" | "cancelled";
  progress: number;
  error: string | null;
  summary: Summary | null;
  ahead: number;
  download_name: string;
  saved?: boolean;
};

const GROUPS: Array<{ title: string; ids: ConvertType[] }> = [
  { title: "文档", ids: ["pdf_to_docx", "word_to_pdf", "pdf_to_images"] },
  { title: "演示文稿", ids: ["ppt_to_images", "ppt_to_pdf"] },
  { title: "图片", ids: ["images_to_pptx", "images_to_pdf"] },
];

const KINDS: Array<{ id: ConvertType; title: string; detail: string; accept: string; tone: string; mark: string }> = [
  { id: "pdf_to_docx", title: "PDF → Word", detail: "有文字层的 PDF 转成可编辑文档", accept: ".pdf,application/pdf", tone: "blue", mark: "DOC" },
  { id: "ppt_to_images", title: "PPT → 图片", detail: "按页导出 JPG 或 PNG，可附一张长图", accept: ".ppt,.pptx", tone: "amber", mark: "图" },
  { id: "images_to_pptx", title: "图片 → PPT", detail: "多张图片排序后排进幻灯片，可一页多图", accept: ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp", tone: "emerald", mark: "PPT" },
  { id: "word_to_pdf", title: "Word → PDF", detail: "导出用于发送和打印的 PDF", accept: ".doc,.docx", tone: "indigo", mark: "PDF" },
  { id: "ppt_to_pdf", title: "PPT → PDF", detail: "保住字体和版式，方便提交或打印", accept: ".ppt,.pptx", tone: "orange", mark: "PDF" },
  { id: "pdf_to_images", title: "PDF → 图片", detail: "按页导出 JPG 或 PNG，可附一张长图", accept: ".pdf,application/pdf", tone: "rose", mark: "图" },
  { id: "images_to_pdf", title: "图片 → PDF", detail: "按顺序把多张图片合成一份 PDF", accept: ".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp", tone: "teal", mark: "PDF" },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

async function readError(response: Response): Promise<string> {
  const data = (await response.json().catch(() => null)) as { detail?: string } | null;
  return data?.detail || "请求失败";
}

export function App() {
  const [kind, setKind] = useState<ConvertType>("pdf_to_docx");
  const [pages, setPages] = useState("");
  const [wordMode, setWordMode] = useState("auto");
  const [imageFormat, setImageFormat] = useState("jpg");
  const [quality, setQuality] = useState("standard");
  const [includeHidden, setIncludeHidden] = useState(false);
  const [longImage, setLongImage] = useState(false);
  const [aspect, setAspect] = useState("16:9");
  const [fit, setFit] = useState("contain");
  const [coverTitle, setCoverTitle] = useState("");
  const [deckName, setDeckName] = useState("");
  const [filenameTitles, setFilenameTitles] = useState(false);
  const [perSlide, setPerSlide] = useState("1");
  const [files, setFiles] = useState<LocalFile[]>([]);
  const [over, setOver] = useState(false);
  const [pptReady, setPptReady] = useState(true);
  const [ocrReady, setOcrReady] = useState(true);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState<Record<string, boolean>>({});
  const [jobs, setJobs] = useState<Job[]>([]);
  const dragIndex = useRef<number | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const resultRef = useRef<HTMLDivElement>(null);
  const notified = useRef<Set<string>>(new Set());
  const settled = useRef<Set<string>>(new Set());
  const savingRef = useRef<Set<string>>(new Set());

  const current = KINDS.find((item) => item.id === kind)!;
  const multiple = kind === "images_to_pptx" || kind === "images_to_pdf";
  const needsOffice = kind === "ppt_to_images" || kind === "ppt_to_pdf" || kind === "word_to_pdf";

  useEffect(() => {
    fetch("/api/health")
      .then((response) => response.json())
      .then((data: { ppt?: boolean; ocr?: boolean }) => {
        setPptReady(Boolean(data.ppt));
        setOcrReady(Boolean(data.ocr));
      })
      .catch(() => setPptReady(false));
  }, []);

  const pendingKey = jobs
    .filter((item) => item.status === "queued" || item.status === "running")
    .map((item) => item.id)
    .join(",");

  useEffect(() => {
    if (!pendingKey) return;
    const timer = window.setInterval(async () => {
      const ids = pendingKey.split(",");
      const updates = await Promise.all(
        ids.map(async (id) => {
          const response = await fetch(`/api/jobs/${id}`);
          if (!response.ok) return null;
          return (await response.json()) as Job;
        }),
      );
      setJobs((current) =>
        current.map((item) => updates.find((update) => update && update.id === item.id) ?? item),
      );
    }, 1000);
    return () => window.clearInterval(timer);
  }, [pendingKey]);

  const jobKey = jobs.map((item) => `${item.id}:${item.status}`).join(",");

  useEffect(() => {
    const terminal = jobs.filter((item) => item.status === "succeeded" || item.status === "failed" || item.status === "expired" || item.status === "cancelled");
    const fresh = terminal.filter((item) => !settled.current.has(item.id));
    if (!fresh.length) return;
    for (const item of fresh) settled.current.add(item.id);
    resultRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    const finished = fresh.filter((item) => item.status === "succeeded" && !notified.current.has(item.id));
    if (!finished.length || document.visibilityState !== "hidden") return;
    if (typeof Notification === "undefined" || Notification.permission !== "granted") return;
    for (const item of finished) notified.current.add(item.id);
    const note = new Notification("转换完成，可以下载", {
      body: finished.length === 1 ? finished[0].download_name : `${finished.length} 个文件可以下载`,
    });
    note.onclick = () => {
      window.focus();
      note.close();
    };
  }, [jobKey]);

  const hint = useMemo(() => {
    if (kind === "pdf_to_docx") return "PDF 不超过 50 MB。一次最多 10 个，按顺序排队。扫描件默认为贴图，需要文字时可选识别。";
    if (kind === "ppt_to_images" || kind === "ppt_to_pdf") return "PPT 或 PPTX 不超过 100 MB。一次最多 10 个，按顺序排队。默认跳过隐藏页。";
    if (kind === "word_to_pdf") return "DOC 或 DOCX 不超过 100 MB。一次最多 10 个，按顺序排队。有密码的文件会直接拒绝。";
    if (kind === "pdf_to_images") return "PDF 不超过 50 MB。一次最多 10 个，按顺序排队。可以只导出选中页。";
    if (kind === "images_to_pptx") return "JPG、PNG 或 WEBP。单张不超过 20 MB，一次最多 50 张。可以一页放 1、2 或 4 张。";
    return "JPG、PNG 或 WEBP。单张不超过 20 MB，一次最多 50 张。可以拖动调整顺序。";
  }, [kind]);

  function addFiles(list: FileList | File[]) {
    const incoming = Array.from(list);
    const limit = multiple ? 50 : 10;
    const allowed = new Set(current.accept.split(",").map((item) => item.trim().toLowerCase()).filter((item) => item.startsWith(".")));
    let skippedType = 0;
    const accepted = incoming.filter((file) => {
      const dot = file.name.lastIndexOf(".");
      const suffix = dot >= 0 ? file.name.slice(dot).toLowerCase() : "";
      if (allowed.size && !allowed.has(suffix)) {
        skippedType += 1;
        return false;
      }
      return true;
    });
    const room = Math.max(0, limit - files.length);
    const taken = accepted.slice(0, room);
    const overflow = accepted.length - taken.length;
    if (!taken.length && !skippedType && !overflow) return;
    if (skippedType || overflow > 0) {
      const reasons = [];
      if (skippedType) reasons.push("格式不符的已跳过");
      if (overflow > 0) reasons.push(`一次最多 ${limit} 个，多出的没有加入`);
      setMessage(reasons.join("，"));
    } else {
      setMessage("");
    }
    if (!taken.length) return;
    setFiles((currentFiles) => [...currentFiles, ...taken.map((file) => ({ id: crypto.randomUUID(), file }))].slice(0, limit));
  }

  function moveFile(from: number, to: number) {
    if (to < 0 || to >= files.length || from === to) return;
    setFiles((currentFiles) => {
      const next = [...currentFiles];
      const [item] = next.splice(from, 1);
      next.splice(to, 0, item);
      return next;
    });
  }

  function optionPayload() {
    if (kind === "pdf_to_docx") return { pages, word_mode: wordMode };
    if (kind === "ppt_to_images" || kind === "pdf_to_images") {
      return {
        pages,
        image_format: imageFormat,
        quality,
        include_hidden: kind === "ppt_to_images" && includeHidden,
        long_image: longImage,
      };
    }
    if (kind === "ppt_to_pdf") return { pages, include_hidden: includeHidden };
    if (kind === "images_to_pptx") {
      return { aspect, fit, per_slide: perSlide, cover_title: coverTitle, deck_name: deckName, filename_titles: filenameTitles };
    }
    return {};
  }

  async function submit(sample: boolean) {
    if (!sample && !files.length) {
      setMessage("请先选择文件");
      return;
    }
    if (kind === "pdf_to_docx" && wordMode === "ocr" && !ocrReady) {
      setMessage("服务器还没有安装文字识别");
      return;
    }
    if (pages.trim() && kind !== "word_to_pdf" && kind !== "images_to_pdf" && kind !== "images_to_pptx" && !/^[0-9,\-\s]+$/.test(pages)) {
      setMessage("页码请写成 1-3,5 这种格式");
      return;
    }
    if (typeof Notification !== "undefined" && Notification.permission === "default") {
      void Notification.requestPermission();
    }
    setBusy(true);
    setMessage("");
    setJobs([]);
    try {
      const body = new FormData();
      body.append("type", kind);
      body.append("options", JSON.stringify(optionPayload()));
      if (!sample) {
        for (const item of files) body.append("files", item.file);
      }
      const response = await fetch(sample ? "/api/jobs/sample" : "/api/jobs", { method: "POST", body });
      if (!response.ok) throw new Error(await readError(response));
      const payload = (await response.json()) as Job & { jobs?: Job[] };
      setJobs(payload.jobs?.length ? payload.jobs : [payload]);
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "上传失败");
    } finally {
      setBusy(false);
    }
  }

  function markSaved(id: string) {
    setJobs((current) => current.map((item) => (item.id === id ? { ...item, saved: true } : item)));
  }

  async function saveJob(job: Job) {
    if (job.saved || savingRef.current.has(job.id)) return;
    savingRef.current.add(job.id);
    setSaving((current) => ({ ...current, [job.id]: true }));
    try {
      const response = await fetch(`/api/jobs/${job.id}/download`);
      if (!response.ok) {
        if (response.status === 410) {
          markSaved(job.id);
          return;
        }
        setMessage(await readError(response));
        return;
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = job.download_name;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      markSaved(job.id);
    } finally {
      savingRef.current.delete(job.id);
      setSaving((current) => ({ ...current, [job.id]: false }));
    }
  }

  async function saveReady() {
    const ready = jobs.filter((item) => item.status === "succeeded" && !item.saved);
    await Promise.all(ready.map((item) => saveJob(item)));
  }

  async function cancel(id: string) {
    const response = await fetch(`/api/jobs/${id}/cancel`, { method: "POST" });
    if (!response.ok) {
      setMessage(await readError(response));
      return;
    }
    const next = (await response.json()) as Job;
    setJobs((current) => current.map((item) => (item.id === next.id ? next : item)));
  }

  function statusText(job: Job) {
    return job.status === "queued"
      ? job.ahead > 0
        ? `排队中，前面还有 ${job.ahead} 个任务`
        : "排队中，即将开始"
      : job.status === "running"
        ? "正在转换"
        : job.status === "succeeded"
          ? job.saved
            ? "转换完成"
            : "转换完成，可以下载"
        : job.status === "cancelled"
          ? "已取消，临时文件已删除"
          : job.status === "expired"
            ? job.error || "文件已删除"
            : job.error || "转换失败";
  }

  return (
    <main className="page">
      <header className="header">
        <div className="brand">
          <svg viewBox="0 0 32 32" aria-hidden="true">
            <rect width="32" height="32" rx="8" fill="#1d4ed8" />
            <path d="M8.5 8h10.2L23.5 13v11.5h-15z" fill="#fff" />
            <path d="M18.7 8v5h5" fill="#fbbf24" />
          </svg>
          <span>页渡</span>
        </div>
        <h1>想转换什么？</h1>
        <p className="lede">PDF、Word、演示文稿和图片，直接换成需要的格式。</p>
      </header>

      <section
        className={over ? "composer over" : "composer"}
        onDragOver={(event) => {
          event.preventDefault();
          setOver(true);
        }}
        onDragLeave={(event) => {
          const next = event.relatedTarget;
          if (next instanceof Node && event.currentTarget.contains(next)) return;
          setOver(false);
        }}
          onDrop={(event) => {
            event.preventDefault();
            setOver(false);
            if (dragIndex.current !== null) return;
            if (event.dataTransfer.files.length) addFiles(event.dataTransfer.files);
          }}
      >
        {files.length === 0 ? (
          <button className="placeholder" type="button" onClick={() => inputRef.current?.click()}>
            <span className={`drop-icon ${current.tone}`}>{current.mark}</span>
            <span>
              <strong>把文件拖到这里，或点击选择</strong>
              <small>{current.detail}</small>
            </span>
          </button>
        ) : (
          <ul className="chips">
            {files.map((item, index) => (
              <li
                key={item.id}
                draggable={files.length > 1}
                onDragStart={() => {
                  dragIndex.current = index;
                }}
                onDragOver={(event) => event.preventDefault()}
                onDrop={(event) => {
                  event.preventDefault();
                  event.stopPropagation();
                  if (dragIndex.current === null) return;
                  moveFile(dragIndex.current, index);
                  dragIndex.current = null;
                }}
              >
                <span className="chip-mark">{index + 1}</span>
                <span className="chip-name">
                  {item.file.name}
                  <small>{formatBytes(item.file.size)}</small>
                </span>
                {files.length > 1 && (
                  <span className="chip-order">
                    <button type="button" onClick={() => moveFile(index, index - 1)} aria-label="上移">
                      ↑
                    </button>
                    <button type="button" onClick={() => moveFile(index, index + 1)} aria-label="下移">
                      ↓
                    </button>
                  </span>
                )}
                <button
                  className="chip-remove"
                  type="button"
                  aria-label="移除"
                  onClick={() => setFiles((currentFiles) => currentFiles.filter((file) => file.id !== item.id))}
                >
                  ×
                </button>
              </li>
            ))}
          </ul>
        )}
        <input
          ref={inputRef}
          type="file"
          accept={current.accept}
          multiple
          onChange={(event) => {
            if (event.target.files) addFiles(event.target.files);
            event.target.value = "";
          }}
        />

        {needsOffice && !pptReady && (
          <p className="notice">当前服务没有 LibreOffice，Word 和演示文稿转换还不能用。PDF 与图片之间的转换可以继续使用。</p>
        )}
        {kind === "pdf_to_docx" && wordMode === "ocr" && !ocrReady && (
          <p className="notice">当前服务没有文字识别组件，识别扫描件还不能用。</p>
        )}

        {kind !== "word_to_pdf" && kind !== "images_to_pdf" && <div className="options">
          {(kind === "pdf_to_docx" || kind === "ppt_to_images" || kind === "ppt_to_pdf" || kind === "pdf_to_images") && (
            <label>
              页码
              <input value={pages} placeholder="留空表示全部，例如 1-3,5" onChange={(event) => setPages(event.target.value)} />
            </label>
          )}
          {kind === "pdf_to_docx" && (
            <label>
              Word 结果
              <select value={wordMode} onChange={(event) => setWordMode(event.target.value)}>
                <option value="auto">自动：扫描件按页贴图</option>
                <option value="editable">可编辑文字</option>
                <option value="images">按页贴图，保住版式</option>
                <option value="ocr">识别扫描件文字</option>
              </select>
            </label>
          )}
          {(kind === "ppt_to_images" || kind === "pdf_to_images") && (
            <>
              <label>
                格式
                <select value={imageFormat} onChange={(event) => setImageFormat(event.target.value)}>
                  <option value="jpg">JPG</option>
                  <option value="png">PNG</option>
                </select>
              </label>
              <label>
                清晰度
                <select value={quality} onChange={(event) => setQuality(event.target.value)}>
                  <option value="standard">标准</option>
                  <option value="hd">高清</option>
                </select>
              </label>
              {kind === "ppt_to_images" && (
                <label className="check">
                  <input type="checkbox" checked={includeHidden} onChange={(event) => setIncludeHidden(event.target.checked)} />
                  连隐藏页一起导出
                </label>
              )}
              <label className="check">
                <input type="checkbox" checked={longImage} onChange={(event) => setLongImage(event.target.checked)} />
                ZIP 里附一张竖向长图
              </label>
            </>
          )}
          {kind === "ppt_to_pdf" && (
            <label className="check">
              <input type="checkbox" checked={includeHidden} onChange={(event) => setIncludeHidden(event.target.checked)} />
              连隐藏页一起导出
            </label>
          )}
          {kind === "images_to_pptx" && (
            <>
              <label>
                文稿名
                <input value={deckName} placeholder="留空则使用第一张图片的文件名" onChange={(event) => setDeckName(event.target.value)} />
              </label>
              <label>
                封面标题
                <input value={coverTitle} placeholder="留空则不加封面" onChange={(event) => setCoverTitle(event.target.value)} />
              </label>
              <label>
                页面比例
                <select value={aspect} onChange={(event) => setAspect(event.target.value)}>
                  <option value="16:9">16:9</option>
                  <option value="4:3">4:3</option>
                </select>
              </label>
              <label>
                图片显示
                <select value={fit} onChange={(event) => setFit(event.target.value)}>
                  <option value="contain">完整显示，留白</option>
                  <option value="cover">铺满裁切</option>
                </select>
              </label>
              <label>
                每页张数
                <select value={perSlide} onChange={(event) => setPerSlide(event.target.value)}>
                  <option value="1">1 张</option>
                  <option value="2">2 张并排</option>
                  <option value="4">4 张四宫格</option>
                </select>
              </label>
              <label className="check">
                <input type="checkbox" checked={filenameTitles} onChange={(event) => setFilenameTitles(event.target.checked)} />
                用文件名作为该页标题
              </label>
            </>
          )}
        </div>}

        <div className="composer-bar">
          <p>{hint}</p>
          <div className="bar-actions">
            {files.length > 0 && (
              <button className="linkish" type="button" onClick={() => inputRef.current?.click()}>
                添加文件
              </button>
            )}
            <button className="secondary" type="button" disabled={busy} onClick={() => submit(true)}>
              用示例试一次
            </button>
            <button className="primary" type="button" disabled={busy || !files.length} onClick={() => submit(false)}>
              {busy ? "正在上传" : "开始转换"}
            </button>
          </div>
        </div>
      </section>

      {message && <div className="notice">{message}</div>}

      {jobs.length > 0 && (
        <div className="results" ref={resultRef}>
          {jobs.filter((item) => item.status === "succeeded" && !item.saved).length > 1 && (
            <button className="secondary save-all" type="button" onClick={() => saveReady()}>
              全部保存
            </button>
          )}
          {jobs.map((job) => (
            <div
              key={job.id}
              className={
                job.status === "succeeded"
                  ? "result"
                  : job.status === "failed" || job.status === "expired" || job.status === "cancelled"
                    ? "notice"
                    : "pending"
              }
            >
              <h2>{statusText(job)}</h2>
              {(jobs.length > 1 || job.saved || job.status !== "succeeded") && <p className="job-name">{job.download_name}</p>}
              {(job.status === "queued" || job.status === "running") && (
                <>
                  <div className={job.status === "running" ? "progress running" : "progress"}>
                    <span style={job.status === "running" ? undefined : { width: `${Math.max(job.progress, 8)}%` }} />
                  </div>
                  <button className="linkish" type="button" onClick={() => cancel(job.id)}>
                    取消这个任务
                  </button>
                </>
              )}
              {job.status === "succeeded" && job.summary && (
                <>
                  <p>
                    {job.summary.pages ? `${job.summary.pages} 页` : "已完成"}
                    {typeof job.summary.bytes === "number" ? ` · ${formatBytes(job.summary.bytes)}` : ""}
                    {job.summary.skipped_hidden ? ` · 已跳过 ${job.summary.skipped_hidden} 个隐藏页` : ""}
                    {job.summary.long_image ? " · ZIP 内含 long.jpg" : ""}
                  </p>
                  {job.summary.note && <p>{job.summary.note}</p>}
                  {job.summary.previews && job.summary.previews.length > 0 && (
                    <div className="previews">
                      {job.summary.previews.map((src, index) => (
                        <img key={src} src={src} alt={`第 ${index + 1} 页`} />
                      ))}
                    </div>
                  )}
                  <button
                    className={job.saved ? "primary saved" : "primary"}
                    type="button"
                    disabled={job.saved || saving[job.id]}
                    onClick={() => saveJob(job)}
                  >
                    {job.saved ? "已保存" : saving[job.id] ? "正在保存" : `下载 ${job.download_name}`}
                  </button>
                </>
              )}
            </div>
          ))}
        </div>
      )}

      <section className="groups">
        {GROUPS.map((group) => (
          <div key={group.title} className="group">
            <h2>{group.title}</h2>
            <div className={group.ids.length === 3 ? "kinds cols-3" : "kinds cols-2"}>
              {group.ids.map((id) => {
                const item = KINDS.find((entry) => entry.id === id)!;
                return (
                  <button
                    key={item.id}
                    className={kind === item.id ? `kind active ${item.tone}` : `kind ${item.tone}`}
                    type="button"
                    onClick={() => {
                      setKind(item.id);
                      setFiles([]);
                      setJobs([]);
                      setMessage("");
                    }}
                  >
                    <span className="mark">{item.mark}</span>
                    <span>
                      <strong>{item.title}</strong>
                      <small>{item.detail}</small>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </section>
    </main>
  );
}
