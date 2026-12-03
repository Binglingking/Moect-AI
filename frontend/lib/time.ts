/**
 * Beijing-time helpers shared by the AI pages and the message preview.
 *
 * `toISOString()` returns UTC, but every timestamp in the archive and every
 * label in this program is Beijing time. Mixing the two shifted ranges by
 * eight hours, so all conversion here goes through an explicit +08:00 offset
 * regardless of the computer's own time zone.
 */
export const BEIJING_OFFSET=8*3600
export const DAY=86400

const shifted=(ts:number)=>new Date((ts+BEIJING_OFFSET)*1000)
const pad=(value:number)=>String(value).padStart(2,'0')

export function beijingParts(ts:number){
  const date=shifted(ts)
  return {year:date.getUTCFullYear(),month:date.getUTCMonth()+1,day:date.getUTCDate(),
    hour:date.getUTCHours(),minute:date.getUTCMinutes(),second:date.getUTCSeconds(),
    weekday:date.getUTCDay()}
}

/** 'YYYY-MM-DDTHH:mm' in Beijing time, the value format of the range picker. */
export function toRangeValue(ts?:number){
  if(!ts)return ''
  const p=beijingParts(ts)
  return `${p.year}-${pad(p.month)}-${pad(p.day)}T${pad(p.hour)}:${pad(p.minute)}`
}

/** Parse an input value as Beijing time; a bare date fills the day edge. */
export function fromRangeValue(value:string,edge:'start'|'end'='start'){
  if(!value)return undefined
  const text=value.trim().replace(' ','T')
  const match=/^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?$/.exec(text)
  if(!match)return undefined
  const [,year,month,day,hour,minute,second]=match
  const date=Date.UTC(Number(year),Number(month)-1,Number(day),
    hour===undefined?0:Number(hour),minute===undefined?0:Number(minute),
    second===undefined?0:Number(second))
  const stamp=Math.floor(date/1000)-BEIJING_OFFSET
  return edge==='end'&&hour===undefined?stamp+DAY-1:stamp
}

export function dayStart(ts=Math.floor(Date.now()/1000)){
  return fromRangeValue(toRangeValue(ts).slice(0,10),'start') as number
}

export function dayEnd(ts=Math.floor(Date.now()/1000)){
  return fromRangeValue(toRangeValue(ts).slice(0,10),'end') as number
}

export function nowTs(){return Math.floor(Date.now()/1000)}

export function formatBeijing(ts?:number,{seconds=false,dateOnly=false}={}){
  if(!ts)return '—'
  const p=beijingParts(ts)
  const time=`${pad(p.hour)}:${pad(p.minute)}${seconds?':'+pad(p.second):''}`
  return dateOnly?`${p.year}-${pad(p.month)}-${pad(p.day)}`:`${p.year}-${pad(p.month)}-${pad(p.day)} ${time}`
}

/** Short label for a range; empty bounds mean "all time"/"open ended". */
export function rangeLabel(start?:number,end?:number){
  if(!start&&!end)return '全部时间'
  if(start&&!end)return `${formatBeijing(start,{dateOnly:true})} 起`
  if(!start&&end)return `截至 ${formatBeijing(end,{dateOnly:true})}`
  return `${formatBeijing(start,{dateOnly:true})} 至 ${formatBeijing(end,{dateOnly:true})}`
}

export function fullRangeLabel(start?:number,end?:number){
  if(!start&&!end)return '全部时间'
  if(start&&!end)return `${formatBeijing(start)} 起`
  if(!start&&end)return `截至 ${formatBeijing(end)}`
  return `${formatBeijing(start)} 至 ${formatBeijing(end)}`
}
