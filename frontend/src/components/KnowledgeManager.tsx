import { useEffect, useRef, useState } from 'react';
import {
  Database,
  FileText,
  Loader2,
  Plus,
  Search,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../api/client';
import type { KBDocument, KBSearchHit, KnowledgeBase, RetrievalMode } from '../types';

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function KnowledgeManager({ rerankAvailable, modesAvailable }: {
  rerankAvailable: boolean;
  modesAvailable: boolean;
}) {
  const [kbs, setKbs] = useState<KnowledgeBase[]>([]);
  const [selectedKbId, setSelectedKbId] = useState<string | null>(null);
  const [docs, setDocs] = useState<KBDocument[]>([]);
  const [loadingKbs, setLoadingKbs] = useState(false);
  const [loadingDocs, setLoadingDocs] = useState(false);

  // Create form
  const [newName, setNewName] = useState('');
  const [newDesc, setNewDesc] = useState('');
  const [creating, setCreating] = useState(false);

  // Upload
  const [chunkSize, setChunkSize] = useState(400);
  const [chunkOverlap, setChunkOverlap] = useState(60);
  const [uploading, setUploading] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Recall test
  const [searchQuery, setSearchQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchHits, setSearchHits] = useState<KBSearchHit[] | null>(null);
  const [mode, setMode] = useState<RetrievalMode>('hybrid');
  const [rerank, setRerank] = useState(true);
  const [elapsed, setElapsed] = useState(0);
  const useRerank = mode === 'hybrid' && rerankAvailable && rerank;

  // Feedback banner
  const [notice, setNotice] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const selectedKb = kbs.find((k) => k.id === selectedKbId) ?? null;
  const docsRequest = useRef(0);
  const searchRequest = useRef(0);
  const listRequest = useRef(0);

  const invalidateHits = () => {
    searchRequest.current++;
    setSearching(false);
    setSearchHits(null);
  };

  const loadKbs = async () => {
    const request = ++listRequest.current;
    setLoadingKbs(true);
    try {
      const list = await api.listKBs();
      if (request !== listRequest.current) return;
      setKbs(list);
      setSelectedKbId((id) => list.some((k) => k.id === id) ? id : list[0]?.id ?? null);
    } catch (err) {
      setNotice({ type: 'error', text: (err as Error).message });
    } finally {
      if (request === listRequest.current) setLoadingKbs(false);
    }
  };

  const loadDocs = async (kbId: string) => {
    const request = ++docsRequest.current;
    setLoadingDocs(true);
    try {
      const list = await api.listKBDocuments(kbId);
      if (request === docsRequest.current) setDocs(list);
    } catch (err) {
      if (request !== docsRequest.current) return;
      setNotice({ type: 'error', text: (err as Error).message });
    } finally {
      if (request === docsRequest.current) setLoadingDocs(false);
    }
  };

  useEffect(() => {
    void loadKbs();
  }, []);

  useEffect(() => {
    setDocs([]);
    docsRequest.current++;
    invalidateHits();
    if (selectedKbId) void loadDocs(selectedKbId);
  }, [selectedKbId, selectedKb?.updated_at]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newName.trim()) return;
    setCreating(true);
    setNotice(null);
    try {
      const created = await api.createKB(newName.trim(), newDesc.trim());
      setNewName('');
      setNewDesc('');
      await loadKbs();
      setSelectedKbId(created.id);
      setNotice({ type: 'success', text: `知识库「${created.name}」创建成功！` });
    } catch (err) {
      setNotice({ type: 'error', text: (err as Error).message });
    } finally {
      setCreating(false);
    }
  };

  const handleDeleteKb = async (kb: KnowledgeBase) => {
    if (!window.confirm(`确定要彻底删除知识库「${kb.name}」及其所有文档和向量索引吗？`)) return;
    setNotice(null);
    try {
      await api.deleteKB(kb.id);
      await loadKbs();
      setNotice({ type: 'success', text: `已删除知识库「${kb.name}」` });
    } catch (err) {
      setNotice({ type: 'error', text: (err as Error).message });
    }
  };

  const handleUploadDocs = async (fileList: FileList | null) => {
    if (!selectedKb || !fileList || fileList.length === 0) return;
    if (!Number.isInteger(chunkSize) || chunkSize < 100 || chunkSize > 2000 ||
        !Number.isInteger(chunkOverlap) || chunkOverlap < 0 || chunkOverlap > Math.min(500, chunkSize / 2)) {
      setNotice({ type: 'error', text: '单段长度应为 100–2000 的整数，重叠长度应为 0–500 的整数，且不超过单段长度的一半。' });
      if (fileInputRef.current) fileInputRef.current.value = '';
      return;
    }
    setUploading(true);
    setNotice(null);
    try {
      const res = await api.uploadKBDocuments(
        selectedKb.id,
        Array.from(fileList),
        chunkSize,
        chunkOverlap,
      );
      await loadKbs();
      if (res.failed.length === 0) {
        setNotice({
          type: 'success',
          text: `成功入库 ${res.succeeded.length} 篇文档，已完成切片与批量向量化！`,
        });
      } else {
        const failText = res.failed.map((f) => `${f.filename}: ${f.error}`).join('；');
        setNotice({
          type: 'error',
          text: `成功 ${res.succeeded.length} 篇，失败 ${res.failed.length} 篇（${failText}）`,
        });
      }
    } catch (err) {
      setNotice({ type: 'error', text: (err as Error).message });
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = '';
    }
  };

  const handleDeleteDoc = async (doc: KBDocument) => {
    if (!selectedKb || doc.kb_id !== selectedKb.id || !window.confirm(`确定删除文档「${doc.filename}」吗？`)) return;
    setNotice(null);
    try {
      await api.deleteKBDocument(selectedKb.id, doc.id);
      await loadKbs();
      setNotice({ type: 'success', text: `已删除文档「${doc.filename}」并更新向量索引` });
    } catch (err) {
      setNotice({ type: 'error', text: (err as Error).message });
    }
  };

  const handleSearchTest = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedKb || !searchQuery.trim() || searching) return;
    const request = ++searchRequest.current;
    setSearchHits(null);
    setSearching(true);
    setNotice(null);
    try {
      const start = performance.now();
      const hits = await api.searchKB(searchQuery.trim(), selectedKb.name, 5, useRerank, mode);
      if (request === searchRequest.current) {
        setElapsed(performance.now() - start);
        setSearchHits(hits);
      }
    } catch (err) {
      if (request !== searchRequest.current) return;
      setNotice({ type: 'error', text: (err as Error).message });
    } finally {
      if (request === searchRequest.current) setSearching(false);
    }
  };

  return (
    <div className="flex-1 flex flex-col h-screen bg-slate-50 overflow-hidden">
      <header className="h-14 px-6 bg-white border-b border-slate-200 flex items-center justify-between shrink-0">
        <div className="flex items-center gap-2">
          <Database className="w-5 h-5 text-indigo-600" />
          <h1 className="font-semibold text-slate-800">知识库与向量索引管理</h1>
          <span className="text-xs text-slate-400 hidden sm:inline">
            FAISS 余弦检索 + BM25 中文分词 + RRF 融合
          </span>
        </div>
      </header>

      {notice && (
        <div
          className={`mx-6 mt-4 px-4 py-2.5 rounded-xl text-xs border flex items-center justify-between ${
            notice.type === 'success'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-rose-50 border-rose-200 text-rose-800'
          }`}
        >
          <span>{notice.text}</span>
          <button type="button" onClick={() => setNotice(null)} className="font-semibold ml-4">
            关闭
          </button>
        </div>
      )}

      <div className="flex-1 overflow-hidden grid grid-cols-1 lg:grid-cols-12 gap-5 p-6">
        {/* Left: KB List & Create */}
        <div className="lg:col-span-4 flex flex-col gap-4 overflow-y-auto pr-1">
          <form
            onSubmit={handleCreate}
            className="bg-white rounded-2xl border border-slate-200 p-4 space-y-3 shadow-2xs"
          >
            <div className="text-sm font-semibold text-slate-800 flex items-center gap-1.5">
              <Plus className="w-4 h-4 text-indigo-600" />
              新建知识库
            </div>
            <input
              value={newName}
              maxLength={60}
              onChange={(e) => setNewName(e.target.value)}
              placeholder="知识库名称（如：公司制度、黑神话资料）"
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500"
              required
            />
            <textarea
              rows={2}
              value={newDesc}
              maxLength={500}
              onChange={(e) => setNewDesc(e.target.value)}
              placeholder="简介（重要：Agent 会根据简介判断何时检索此知识库）"
              className="w-full rounded-xl border border-slate-200 px-3 py-2 text-sm focus:outline-none focus:border-indigo-500 resize-none"
            />
            <button
              type="submit"
              disabled={creating || !newName.trim()}
              className="w-full py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 disabled:bg-slate-200 text-white text-sm font-medium transition-colors"
            >
              {creating ? '创建中…' : '创建知识库'}
            </button>
          </form>

          <div className="bg-white rounded-2xl border border-slate-200 p-4 flex-1 shadow-2xs">
            <div className="text-xs font-medium text-slate-400 uppercase tracking-wider mb-3">
              已有知识库 ({kbs.length})
            </div>
            {loadingKbs ? (
              <div className="py-8 flex justify-center text-slate-400">
                <Loader2 className="w-5 h-5 animate-spin" />
              </div>
            ) : kbs.length === 0 ? (
              <div className="py-8 text-center text-xs text-slate-400">暂无知识库，请先在上方创建</div>
            ) : (
              <div className="space-y-2">
                {kbs.map((kb) => {
                  const active = kb.id === selectedKbId;
                  return (
                    <div
                      key={kb.id}
                      onClick={() => setSelectedKbId(kb.id)}
                      className={`p-3 rounded-xl border cursor-pointer transition-all ${
                        active
                          ? 'border-indigo-400 bg-indigo-50/70'
                          : 'border-slate-200/80 hover:border-slate-300 bg-white'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <div className="font-semibold text-sm text-slate-800 truncate">{kb.name}</div>
                          <div className="text-xs text-slate-500 line-clamp-2 mt-0.5">
                            {kb.description || '暂无简介'}
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            void handleDeleteKb(kb);
                          }}
                          className="p-1.5 text-slate-400 hover:text-rose-600 rounded-lg hover:bg-white shrink-0"
                          title="删除知识库"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                      <div className="flex items-center gap-3 mt-2 text-[11px] text-slate-400">
                        <span>{kb.document_count} 篇文档</span>
                        <span>·</span>
                        <span>{kb.total_chunks} 个向量片段</span>
                      </div>
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        </div>

        {/* Right: Selected KB Detail */}
        <div className="lg:col-span-8 overflow-y-auto pr-1 space-y-5">
          {!selectedKb ? (
            <div className="h-full bg-white rounded-2xl border border-slate-200 flex flex-col items-center justify-center text-slate-400 p-10">
              <Database className="w-10 h-10 mb-3 opacity-30" />
              <div className="text-sm">请在左侧选择或创建一个知识库</div>
            </div>
          ) : (
            <>
              {/* Upload Card */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-2xs space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">{selectedKb.name}</h2>
                    <p className="text-xs text-slate-500 mt-0.5">{selectedKb.description || '暂无简介'}</p>
                  </div>
                  <span className="text-[11px] px-2.5 py-1 rounded-full bg-slate-100 text-slate-600 font-mono">
                    {selectedKb.embedding_model}
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-xs text-slate-500 mb-1">单段最大长度 (chunk_size)</label>
                    <input
                      type="number"
                      min={100}
                      max={2000}
                      value={chunkSize}
                      onChange={(e) => setChunkSize(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-sm"
                    />
                  </div>
                  <div>
                    <label className="block text-xs text-slate-500 mb-1">相邻重叠长度 (chunk_overlap)</label>
                    <input
                      type="number"
                      min={0}
                      max={Math.min(500, Math.floor(chunkSize / 2))}
                      value={chunkOverlap}
                      onChange={(e) => setChunkOverlap(Number(e.target.value))}
                      className="w-full rounded-xl border border-slate-200 px-3 py-1.5 text-sm"
                    />
                  </div>
                </div>

                <input
                  ref={fileInputRef}
                  type="file"
                  multiple
                  accept=".txt,.md,.pdf,.docx,.csv,.xlsx,.xls,.json,.py"
                  className="hidden"
                  onChange={(e) => void handleUploadDocs(e.target.files)}
                />
                <button
                  type="button"
                  disabled={uploading}
                  onClick={() => fileInputRef.current?.click()}
                  className="w-full border-2 border-dashed border-slate-300 hover:border-indigo-400 hover:bg-indigo-50/40 rounded-2xl py-6 flex flex-col items-center justify-center gap-1.5 transition-colors disabled:opacity-60"
                >
                  {uploading ? (
                    <>
                      <Loader2 className="w-6 h-6 text-indigo-600 animate-spin" />
                      <span className="text-sm font-medium text-indigo-700">正在解析切分并批量向量化…</span>
                    </>
                  ) : (
                    <>
                      <UploadCloud className="w-6 h-6 text-indigo-600" />
                      <span className="text-sm font-medium text-slate-700">点击选择文件上传并向量化入库</span>
                      <span className="text-xs text-slate-400">
                        支持 PDF、Word (.docx)、Markdown、TXT、CSV、Excel、JSON、代码文件（自动 SHA-256 去重）
                      </span>
                    </>
                  )}
                </button>
              </div>

              {/* Document Table */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-2xs">
                <div className="text-sm font-semibold text-slate-800 mb-3">
                  已入库文档 ({docs.length})
                </div>
                {loadingDocs ? (
                  <div className="py-6 flex justify-center text-slate-400">
                    <Loader2 className="w-5 h-5 animate-spin" />
                  </div>
                ) : docs.length === 0 ? (
                  <div className="py-6 text-center text-xs text-slate-400">当前知识库暂无文档</div>
                ) : (
                  <div className="divide-y divide-slate-100">
                    {docs.map((doc) => (
                      <div key={doc.id} className="py-2.5 flex items-center justify-between gap-3 text-sm">
                        <div className="flex items-center gap-2.5 min-w-0">
                          <FileText className="w-4 h-4 text-indigo-500 shrink-0" />
                          <div className="min-w-0">
                            <div className="font-medium text-slate-800 truncate">{doc.filename}</div>
                            <div className="text-xs text-slate-400">
                              {formatBytes(doc.file_size)} · {doc.chunk_count} 片段 · chunk {doc.chunk_size}/{doc.chunk_overlap}
                            </div>
                          </div>
                        </div>
                        <button
                          type="button"
                          onClick={() => void handleDeleteDoc(doc)}
                          className="p-1.5 text-slate-400 hover:text-rose-600 hover:bg-rose-50 rounded-lg transition-colors shrink-0"
                          title="删除该文档"
                        >
                          <Trash2 className="w-4 h-4" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              {/* Live Recall Test */}
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-2xs space-y-3">
                <div className="text-sm font-semibold text-slate-800 flex items-center gap-1.5">
                  <Search className="w-4 h-4 text-indigo-600" />
                  检索效果测试
                  <a href="/retrieval-report.html" target="_blank" rel="noopener noreferrer"
                    className="ml-auto text-xs font-medium text-indigo-700 hover:underline">
                    查看 300 题评测报告 ↗
                  </a>
                </div>
                <div className="flex items-center flex-wrap gap-3 text-xs">
                  {modesAvailable ? <div className="flex rounded-lg bg-slate-100 p-1 gap-1" role="group" aria-label="检索方式">
                    {([['hybrid', '混合 RRF'], ['vector', '纯向量'], ['bm25', 'BM25 关键词']] as const).map(([key, label]) => (
                      <button key={key} type="button" aria-pressed={mode === key}
                        onClick={() => { invalidateHits(); setMode(key); }}
                        className={`rounded-md px-2.5 py-1.5 font-medium ${mode === key ? 'bg-white shadow-sm text-indigo-700' : 'text-slate-600'}`}>
                        {label}
                      </button>
                    ))}
                  </div> : <span className="text-slate-600">当前后端仅支持混合检索，重启后端可切换方式。</span>}
                  {mode === 'hybrid' && (rerankAvailable ? (
                    <label className="flex items-center gap-1.5 text-slate-600">
                      <input type="checkbox" checked={rerank} className="accent-indigo-600"
                        onChange={(e) => { invalidateHits(); setRerank(e.target.checked); }} />
                      模型重排
                    </label>
                  ) : <span className="text-slate-500">尚未配置重排模型</span>)}
                  {mode === 'bm25' && <span className="text-slate-500">仅本地检索，无需调用模型</span>}
                </div>
                <form onSubmit={handleSearchTest} className="flex gap-2">
                  <input
                    value={searchQuery}
                    maxLength={1000}
                    onChange={(e) => { invalidateHits(); setSearchQuery(e.target.value); }}
                    placeholder={`在「${selectedKb.name}」中输入测试问题…`}
                    className="flex-1 rounded-xl border border-slate-200 px-3.5 py-2 text-sm focus:outline-none focus:border-indigo-500"
                  />
                  <button
                    type="submit"
                    disabled={searching || !searchQuery.trim()}
                    className="px-4 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 disabled:bg-slate-200 text-white text-sm font-medium transition-colors"
                  >
                    {searching ? '检索中…' : '测试召回'}
                  </button>
                </form>

                {searchHits !== null && (
                  <div className="space-y-2 pt-1">
                    <div className="text-xs text-slate-500">
                      返回 {searchHits.length} 条 · 请求耗时 {elapsed.toFixed(1)} ms（含网络）· 不同方法的分数不可直接比较
                    </div>
                    {useRerank && searchHits.length > 0 && !searchHits[0].retrieval_method.includes('+rerank') &&
                      <div className="text-xs text-amber-700">重排服务未返回有效结果，当前展示 RRF 排名。</div>}
                    {searchHits.length === 0 ? (
                      <div className="text-xs text-slate-400 py-3 text-center">未召回到匹配片段</div>
                    ) : (
                      searchHits.map((hit, idx) => (
                        <div
                          key={`${hit.doc_id}-${hit.chunk_index}-${idx}`}
                          className="p-3 rounded-xl bg-slate-50 border border-slate-200/80 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between text-slate-500">
                            <span className="font-medium text-indigo-700">
                              #{idx + 1} · {hit.filename}（片段 {hit.chunk_index}）
                            </span>
                            <span className="font-mono">
                              {hit.retrieval_method} · score={hit.score}
                            </span>
                          </div>
                          <p className="text-slate-700 leading-relaxed whitespace-pre-wrap">{hit.content}</p>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
