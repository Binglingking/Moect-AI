import {useEffect,useRef} from 'react'
import '../../../ui/date-range-picker.js'

export interface DateRangePickerProps {
  startTime?:string
  endTime?:string
  onChange?:(start:string,end:string)=>void
  className?:string
  emptyLabel?:string
  disabled?:boolean
  /** Lets the host page dim/blur content while the calendar is open. */
  onModalChange?:(open:boolean)=>void
}

/** Identical calendar and clock controls in the desktop and offline HTML. */
export function DateRangePicker({startTime='',endTime='',onChange,className,emptyLabel,disabled,onModalChange}:DateRangePickerProps){
  const host=useRef<HTMLDivElement>(null),callback=useRef(onChange),modal=useRef(onModalChange)
  callback.current=onChange;modal.current=onModalChange
  useEffect(()=>{
    const element=document.createElement('moect-date-range')
    const changed=(event:Event)=>{const detail=(event as CustomEvent).detail||{};callback.current?.(detail.start||'',detail.end||'')}
    const opened=(event:Event)=>modal.current?.(!!(event as CustomEvent).detail?.open)
    element.addEventListener('range-change',changed)
    element.addEventListener('moect-calendar-modal',opened)
    host.current?.append(element)
    return()=>{
      element.removeEventListener('range-change',changed)
      element.removeEventListener('moect-calendar-modal',opened)
      element.remove()
    }
  },[])
  useEffect(()=>{
    const element=host.current?.firstElementChild
    element?.setAttribute('start',startTime);element?.setAttribute('end',endTime)
    element?.setAttribute('empty-label',emptyLabel||'选择时间范围')
    element?.toggleAttribute('disabled',!!disabled)
  },[startTime,endTime,emptyLabel,disabled])
  return <div ref={host} className={className}/>
}
