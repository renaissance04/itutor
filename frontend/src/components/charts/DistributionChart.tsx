import ReactECharts from 'echarts-for-react'
import { useMemo } from 'react'
import { MASTERY_COLOR, MASTERY_LABEL } from '@/lib/utils'

export function DistributionChart({
  distribution,
  height = 220,
}: {
  distribution: Record<string, number>
  height?: number
}) {
  const option = useMemo(() => {
    const order = ['mastered', 'basic', 'needs_review', 'not_started']
    const data = order.map((key) => ({
      name: MASTERY_LABEL[key],
      value: distribution[key] || 0,
      itemStyle: { color: MASTERY_COLOR[key] },
    }))
    return {
      tooltip: {
        trigger: 'item',
        formatter: '{b}: {c} 个 ({d}%)',
        backgroundColor: '#172033',
        borderWidth: 0,
        textStyle: { color: '#fff', fontSize: 12 },
      },
      legend: {
        bottom: 0,
        icon: 'circle',
        itemWidth: 8,
        itemHeight: 8,
        textStyle: { color: '#64748B', fontSize: 11 },
      },
      series: [
        {
          type: 'pie',
          radius: ['58%', '80%'],
          center: ['50%', '44%'],
          avoidLabelOverlap: true,
          itemStyle: { borderColor: '#fff', borderWidth: 2, borderRadius: 3 },
          label: { show: false },
          emphasis: { label: { show: false } },
          data,
        },
      ],
    }
  }, [distribution])

  return <ReactECharts option={option} style={{ height, width: '100%' }} notMerge />
}
