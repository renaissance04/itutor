import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { CheckCircle2, ExternalLink, KeyRound, ShieldCheck, Trash2, XCircle } from 'lucide-react'
import { useEffect, useState } from 'react'
import { PageHeader } from '@/components/PageHeader'
import { Badge, ErrorState, PageLoader } from '@/components/ui'
import { errorMessage } from '@/services/api'
import { documentService, llmConfigService, type LLMConfig, type LLMTestResult } from '@/services/learning'

export default function ApiSettings() {
  const qc = useQueryClient()

  const { data: status, isLoading, isError, error, refetch } = useQuery({
    queryKey: ['llm-config'],
    queryFn: () => llmConfigService.get(),
  })
  const { data: presets } = useQuery({
    queryKey: ['llm-presets'],
    queryFn: () => llmConfigService.presets(),
  })
  const { data: embeddingStatus } = useQuery({
    queryKey: ['embedding-status'],
    queryFn: () => documentService.embeddingStatus(),
    staleTime: 60_000,
  })

  const [provider, setProvider] = useState('deepseek')
  const [baseUrl, setBaseUrl] = useState('')
  const [model, setModel] = useState('')
  const [apiKey, setApiKey] = useState('')
  const [msg, setMsg] = useState<{ kind: 'ok' | 'error'; text: string } | null>(null)
  const [testResult, setTestResult] = useState<LLMTestResult | null>(null)
  const [saved, setSaved] = useState<LLMConfig | null>(null)

  const current = saved || status

  // prefill the form from the account's stored (masked) configuration
  useEffect(() => {
    if (!status) return
    if (status.provider) setProvider(status.provider)
    if (status.base_url) setBaseUrl(status.base_url)
    if (status.model) setModel(status.model)
  }, [status])

  const applyPreset = (id: string) => {
    setProvider(id)
    const p = presets?.find((x) => x.id === id)
    if (p) {
      setBaseUrl(p.base_url)
      setModel(p.model)
    }
  }

  const saveMut = useMutation({
    mutationFn: () =>
      llmConfigService.save({
        provider,
        api_key: apiKey || undefined,
        base_url: baseUrl,
        model,
      }),
    onSuccess: (res) => {
      setSaved(res)
      setApiKey('')
      setTestResult(null)
      setMsg({ kind: 'ok', text: '已保存。请点击「测试连接」验证密钥有效后，AI 服务才会解锁。' })
      qc.invalidateQueries({ queryKey: ['llm-config'] })
    },
    onError: (e) => setMsg({ kind: 'error', text: errorMessage(e) }),
  })

  const testMut = useMutation({
    mutationFn: () => llmConfigService.test(),
    onSuccess: (res) => {
      setTestResult(res)
      if (res.ok) {
        setMsg({ kind: 'ok', text: res.detail || '连接成功' })
      } else {
        setMsg({ kind: 'error', text: res.detail || '连接失败' })
      }
      qc.invalidateQueries({ queryKey: ['llm-config'] })
    },
    onError: (e) => {
      setTestResult(null)
      setMsg({ kind: 'error', text: errorMessage(e) })
    },
  })

  const clearMut = useMutation({
    mutationFn: () => llmConfigService.clear(),
    onSuccess: () => {
      setSaved(null)
      setApiKey('')
      setTestResult(null)
      setMsg({ kind: 'ok', text: '已清除 API 配置，AI 服务已锁定' })
      qc.invalidateQueries({ queryKey: ['llm-config'] })
    },
    onError: (e) => setMsg({ kind: 'error', text: errorMessage(e) }),
  })

  if (isLoading) return <PageLoader />
  if (isError) return <ErrorState message={errorMessage(error)} onRetry={() => refetch()} />

  const configured = current?.configured
  const verified = current?.verified
  const currentPreset = presets?.find((p) => p.id === provider)

  return (
    <div className="space-y-5">
      <PageHeader
        title="我的 API 配置"
        desc="每个账号必须接入并验证自己的大模型 API Key 才能使用 AI 教学"
        action={
          <div className="flex items-center gap-2">
            {configured && verified ? (
              <Badge tone="green">已配置并验证</Badge>
            ) : configured ? (
              <Badge tone="amber">已配置 · 待验证</Badge>
            ) : (
              <Badge tone="red">未配置</Badge>
            )}
          </div>
        }
      />

      <div className="card card-pad">
        <div className="flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-brand-500" />
          <h2 className="h3">当前状态</h2>
        </div>
        <div className="mt-3 grid grid-cols-1 gap-2 text-[12.5px] md:grid-cols-2">
          <p className="text-ink-muted">
            状态：
            {configured && verified ? (
              <span className="font-medium text-emerald-600">已配置并验证，可使用 AI 教学</span>
            ) : configured ? (
              <span className="font-medium text-amber-600">已填 Key，但尚未通过连接验证，AI 服务仍锁定</span>
            ) : (
              <span className="font-medium text-danger">未配置，AI 服务已锁定</span>
            )}
          </p>
          <p className="text-ink-muted">
            当前模型：<span className="text-ink">{current?.model || '—'}</span>
          </p>
          <p className="text-ink-muted">
            Base URL：<span className="text-ink">{current?.base_url || '—'}</span>
          </p>
          <p className="text-ink-muted">
            API Key：<span className="text-ink">{current?.api_key_masked || '未填写'}</span>
          </p>
        </div>
        {current?.verified_at && (
          <p className="mt-2 text-[11.5px] text-ink-soft">
            上次验证时间：{new Date(current.verified_at).toLocaleString()}
          </p>
        )}
        {configured && (
          <div className="mt-3">
            <button
              className="btn-secondary btn-sm text-danger"
              disabled={clearMut.isPending}
              onClick={() => {
                if (window.confirm('确定清除你保存的 API 配置吗？清除后 AI 服务将被锁定。')) clearMut.mutate()
              }}
            >
              <Trash2 className="h-3.5 w-3.5" /> 清除配置
            </button>
          </div>
        )}
      </div>

      <div className="card card-pad">
        <h2 className="h3">填写 API 信息</h2>
        <div className="mt-4 grid grid-cols-1 gap-3 md:grid-cols-2">
          <div>
            <label className="label">服务商</label>
            <select className="input" value={provider} onChange={(e) => applyPreset(e.target.value)}>
              {(presets || []).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
              <option value="custom">自定义（OpenAI 兼容）</option>
            </select>
            {currentPreset?.docs_url && (
              <a
                href={currentPreset.docs_url}
                target="_blank"
                rel="noreferrer"
                className="mt-1 inline-flex items-center gap-1 text-[11.5px] text-brand-600 hover:underline"
              >
                获取 API Key <ExternalLink className="h-3 w-3" />
              </a>
            )}
          </div>
          <div>
            <label className="label">模型名称</label>
            <input
              className="input"
              placeholder={currentPreset?.model || '例如 deepseek-chat'}
              value={model}
              onChange={(e) => setModel(e.target.value)}
            />
          </div>
          <div className="md:col-span-2">
            <label className="label">Base URL</label>
            <input
              className="input"
              placeholder={currentPreset?.base_url || 'https://api.deepseek.com/v1'}
              value={baseUrl}
              onChange={(e) => setBaseUrl(e.target.value)}
            />
          </div>
          <div className="md:col-span-2">
            <label className="label">API Key</label>
            <input
              className="input"
              type="password"
              autoComplete="off"
              placeholder={configured ? `已保存（${current?.api_key_masked || '****'}），留空则不修改` : '请输入你的 API Key'}
              value={apiKey}
              onChange={(e) => setApiKey(e.target.value)}
            />
            <p className="mt-1 text-[11px] text-ink-soft">
              密钥仅加密保存在服务端，不会回传给浏览器；修改密钥后需要重新验证。
            </p>
          </div>
        </div>

        <div className="mt-4 flex flex-wrap gap-2">
          <button className="btn-primary" disabled={saveMut.isPending} onClick={() => saveMut.mutate()}>
            {saveMut.isPending ? '保存中…' : '保存配置'}
          </button>
          <button
            className="btn-secondary"
            disabled={testMut.isPending || !configured}
            onClick={() => testMut.mutate()}
          >
            <ShieldCheck className="h-4 w-4" />
            {testMut.isPending ? '测试中…' : '测试连接'}
          </button>
        </div>

        {msg && (
          <div
            className={`mt-3 rounded-btn border px-3 py-2 text-[12.5px] ${
              msg.kind === 'ok'
                ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
                : 'border-red-200 bg-red-50 text-red-600'
            }`}
          >
            {msg.text}
          </div>
        )}
        {testResult && (
          <div className="mt-2 text-[12.5px] text-ink-muted">
            {testResult.ok ? (
              <p className="flex items-center gap-1.5 text-emerald-700">
                <CheckCircle2 className="h-4 w-4" /> 连接成功，模型：{testResult.model}
              </p>
            ) : (
              <p className="flex items-center gap-1.5 text-red-600">
                <XCircle className="h-4 w-4" /> 连接失败：{testResult.detail}
                {testResult.error && <span className="text-ink-soft">（{testResult.error}）</span>}
              </p>
            )}
          </div>
        )}
      </div>

      {/* 文档向量化（Embedding）由平台统一配置，不在此页填写密钥 */}
      <div className="card card-pad mt-5">
        <div className="flex items-center justify-between gap-3">
          <div>
            <h2 className="h3">学习资料向量化（平台统一配置）</h2>
            <p className="muted mt-1 text-[12px] leading-relaxed">
              上传的学习资料由平台的 Embedding 服务统一向量化（独立于你的大模型 API Key，不需要你在这里填写）。
              未配置时上传/检索会被明确拒绝，而不是静默跳过。
            </p>
          </div>
          {embeddingStatus ? (
            <Badge tone={embeddingStatus.configured ? 'green' : 'amber'}>
              {embeddingStatus.configured ? '已就绪' : '未配置'}
            </Badge>
          ) : null}
        </div>
        {embeddingStatus?.configured && (
          <p className="subtle mt-2 text-[11.5px]">
            模型：{embeddingStatus.model}
            {embeddingStatus.dimensions ? ` · 维度 ${embeddingStatus.dimensions}` : ''}
          </p>
        )}
      </div>
    </div>
  )
}
