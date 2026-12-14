import { useState } from 'react'

import { Button } from '@/components/primitives/Button'
import { copyText, groceryAsText, planAsText } from '@/lib/planExport'
import type { MealPlanResult } from '@/types/mealPlan'

/**
 * Take the plan with you. Print uses the browser's own print dialog (which can also save as PDF) with a print
 * stylesheet that drops the controls; the copy buttons put plain text on the clipboard. No library is involved.
 */
export function PlanExportBar({ plan, checked }: { plan: MealPlanResult; checked: string[] }) {
  const [said, setSaid] = useState<string | null>(null)
  async function copy(what: string, text: string): Promise<void> {
    setSaid(
      (await copyText(text)) ? `${what} copied.` : `Could not copy the ${what.toLowerCase()}.`,
    )
  }
  return (
    <div className="flex flex-wrap items-center gap-2 print:hidden" data-testid="plan-export">
      <Button variant="secondary" onClick={() => window.print()}>
        Print or save as PDF
      </Button>
      <Button variant="ghost" onClick={() => void copy('Plan', planAsText(plan))}>
        Copy the week
      </Button>
      <Button
        variant="ghost"
        onClick={() => void copy('Shopping list', groceryAsText(plan, checked))}
      >
        Copy shopping list
      </Button>
      {said && (
        <span className="text-label text-steel-400" role="status">
          {said}
        </span>
      )}
    </div>
  )
}
