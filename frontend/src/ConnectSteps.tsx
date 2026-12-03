import {AlertCircle,Check,Loader2} from 'lucide-react'
import {Progress} from '@/components/ui/progress'

const STEPS = [['keys', '读取凭据'], ['decrypt', '整理数据库'], ['load', '加载会话']] as const

const clock = (seconds?: number) => {
  const value = Math.max(0, Math.round(Number(seconds) || 0))
  if (value < 60) return `${value} 秒`
  return `${Math.floor(value / 60)} 分 ${String(value % 60).padStart(2, '0')} 秒`
}

/**
 * Stage-aware progress for connecting a WeChat archive.
 *
 * A single bar could not explain a slow connect: memory scanning, decrypting
 * 3 GB and loading sessions all looked identical. Each phase now shows its own
 * state, so a long wait is clearly attributable.
 */
export function ConnectSteps({task}:{task:any}){
  const running = task.status === 'running' || task.status === 'queued'
  const failed = task.status === 'failed'
  const done = task.status === 'completed'
  const current = STEPS.findIndex(([id]) => id === task.stage)
  const index = done ? STEPS.length : current >= 0 ? current : (running ? 0 : -1)

  const state = (position:number) => {
    if (done) return 'done'
    if (index < 0) return 'waiting'
    if (position < index) return 'done'
    if (position === index) {
      if (failed) return 'failed'
      if (task.status === 'queued') return 'waiting'
      return 'active'
    }
    return 'waiting'
  }

  const stagePercent = typeof task.stage_progress === 'number' ? task.stage_progress : null

  return <div className="mt-2 space-y-2">
    <ol className="flex items-center gap-1.5 text-[11.5px]" aria-label="连接步骤">
      {STEPS.map(([id, label], position) => {
        const value = state(position)
        const tone = value === 'done' ? 'text-green-700 dark:text-green-400'
          : value === 'active' ? 'text-primary font-medium'
          : value === 'failed' ? 'text-red-600 dark:text-red-400'
          : 'text-muted-foreground/50'
        return <li key={id} className="flex items-center gap-1.5 min-w-0">
          <span className={`flex h-4 w-4 items-center justify-center rounded-full shrink-0 ${
            value === 'done' ? 'bg-green-100 dark:bg-green-950/50'
            : value === 'active' ? 'bg-primary/15'
            : value === 'failed' ? 'bg-red-100 dark:bg-red-950/50'
            : 'bg-black/[0.05] dark:bg-white/[0.08]'}`}>
            {value === 'done' ? <Check className="w-2.5 h-2.5"/>
              : value === 'active' ? <Loader2 className="w-2.5 h-2.5 animate-spin"/>
              : value === 'failed' ? <AlertCircle className="w-2.5 h-2.5"/>
              : <span className="h-1 w-1 rounded-full bg-current opacity-60"/>}
          </span>
          <span className={`truncate ${tone}`}>{label}</span>
          {position < STEPS.length - 1 && <span className="w-4 h-px bg-black/[0.08] dark:bg-white/[0.12] shrink-0"/>}
        </li>
      })}
      {!!task.elapsed && <li className="ml-auto shrink-0 text-[11px] text-muted-foreground/60 tabular-nums">
        已用 {clock(task.elapsed)}
      </li>}
    </ol>
    {running && <div className="flex items-center gap-2">
      <Progress value={stagePercent ?? task.progress ?? 0}
        className="h-1.5 rounded-full flex-1 max-w-[280px]"
        shimmer={!stagePercent}/>
      <span className="text-[11px] text-muted-foreground/60 tabular-nums w-9">
        {stagePercent === null ? `${task.progress ?? 0}%` : `${stagePercent}%`}
      </span>
    </div>}
  </div>
}
