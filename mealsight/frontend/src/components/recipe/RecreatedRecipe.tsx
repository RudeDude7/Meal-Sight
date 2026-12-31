import { MethodNote } from '@/components/recipe/MethodNote'
import { NutritionPanel } from '@/components/recommend/result/NutritionPanel'
import type { ScaledRecipeResponse } from '@/types/recipe'

/**
 * A recipe rebuilt from the recipe database at a serving count: name, time, ingredients, steps, nutrition. It says
 * nothing about what is in the pantry. Shared by History (a cooked meal and a past request, where it is labelled as
 * rebuilt) and the recipe page.
 */
export function RecreatedRecipe({ data }: { data: ScaledRecipeResponse }) {
  const { recipe, scaled, nutrition } = data
  return (
    <div className="flex flex-col gap-6">
      <div>
        <h3 className="text-heading text-ink-900">{scaled.name}</h3>
        <p className="text-label text-steel-400">
          {scaled.cook_time_minutes ? `${scaled.cook_time_minutes} min` : 'Cook time unknown'}
          {scaled.cook_time_adjusted && scaled.cook_time_note ? ` (${scaled.cook_time_note})` : ''}
          {recipe.cuisine ? ` · ${recipe.cuisine}` : ''} · {scaled.target_servings} serving
          {scaled.target_servings === 1 ? '' : 's'}
        </p>
      </div>

      <div className="grid grid-cols-1 gap-8 lg:grid-cols-2">
        <div>
          <h4 className="text-heading text-ink-900">Ingredients</h4>
          <ul className="mt-2 flex flex-col gap-1">
            {scaled.ingredients.map((ing) => (
              <li key={ing.name} className="py-1 text-body-lg text-ink-900">
                {ing.quantity_display}
                {(ing.unit_text ?? ing.unit) ? ` ${ing.unit_text ?? ing.unit}` : ''}{' '}
                {ing.name_text ?? ing.name}
                {ing.notes && ing.notes.length > 0 ? ` (${ing.notes.join('; ')})` : ''}
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h4 className="text-heading text-ink-900">Steps</h4>
          <MethodNote base={scaled.original_servings} cooking={scaled.target_servings} />
          <ol className="mt-2 flex flex-col gap-4">
            {recipe.steps.map((step, index) => (
              <li key={index} className="flex gap-3 text-body-lg text-ink-900">
                <span className="font-mono text-ink-600">{index + 1}.</span>
                <span>{step}</span>
              </li>
            ))}
          </ol>
        </div>
      </div>

      {nutrition && <NutritionPanel nutrition={nutrition} />}
    </div>
  )
}
