import ReactECharts from 'echarts-for-react'
import { useMemo } from 'react'

export function TrendChart({
  data,
  height = 220,
}: {
  data: { date: string; minutes: number; questions: number }[]
  height?: number
}) {
  const option = useMemo(() => {
    const dates = data.map((d) => {
      const dt = new Date(d.date)
      return `${dt.getMonth() + 1}/${dt.getDate()}`
    })
    return {
      grid: { left: 8, right: 8, top: 28, bottom: 4, containLabel: true },
      tooltip: {
        trigger: 'axis',
        axisPointer: { type: 'shadow' },
        backgroundColor: '#172033',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 12 },
      },
      legend: {
        top: 0,
        right: 0,
        itemWidth: 10,
        itemHeight: 10,
        textStyle: { color: '#64748B', fontSize: 11 },
      },
      xAxis: {
        type: 'category',
        data: dates,
        axisLine: { lineStyle: { color: '#E2E8F0' } },
        axisTick: { show: false },
        axisLabel: { color: '#94A3B8', fontSize: 11 },
      },
      yAxis: [
        {
          type: 'value',
          name: '分钟',
          nameTextStyle: { color: '#94A3B8', fontSize: 11 },
          splitLine: { lineStyle: { color: '#F1F5F9' } },
          axisLabel: { color: '#94A3B8', fontSize: 11 },
        },
        {
          type: 'value',
          name: '题数',
          nameTextStyle: { color: '#94A3B8', fontSize: 11 },
          splitLine: { show: false },
          axisLabel: { color: '#94A3B8', fontSize: 11 },
        },
      ],
      series: [
        {
          name: '学习时长',
          type: 'bar',
          barWidth: 18,
          itemStyle: { color: '#C7CDFF', borderRadius: [4, 4, 0, 0] },
          data: data.map((d) => d.minutes),
        },
        {
          name: '答题数',
          type: 'line',
          yAxisIndex: 1,
          smooth: true,
          symbol: 'circle',
          symbolSize: 6,
          lineStyle: { color: '#5267E8', width: 2 },
          itemStyle: { color: '#5267E8' },
          areaStyle: { color: 'rgba(82,103,232,0.08)' },
          data: data.map((d) => d.questions),
        },
      ],
    }
  }, [data])

  return <ReactECharts option={option} style={{ height, width: '100%' }} notMerge />
}
