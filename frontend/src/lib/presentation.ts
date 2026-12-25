export const money = (paise: number) =>
  new Intl.NumberFormat('en-IN', {
    style: 'currency', currency: 'INR', maximumFractionDigits: 2, minimumFractionDigits: 0,
  }).format(paise / 100)

export const titleCase = (value: string) =>
  value.toLowerCase().replaceAll('_', ' ').replace(/^\w/, letter => letter.toUpperCase())

export const dateTime = (value: string) => new Intl.DateTimeFormat('en-IN', {
  dateStyle: 'medium', timeStyle: 'short',
}).format(new Date(value))

const dishPhotos: [RegExp, string, 'plant' | 'meat'][] = [
  [/^butter chicken$/, 'butter-chicken', 'meat'],
  [/^(?:chettinad chicken|chicken chettinad)$/, 'chettinad-chicken', 'meat'],
  [/^(?:spicy |mild )?pani puri$/, 'pani-puri', 'plant'],
  [/^(?:pizza margherita|margherita pizza)$/, 'pizza', 'plant'],
  [/^(?:hyderabadi )?chicken (?:dum )?biryani$/, 'biryani', 'meat'],
  [/^(?:veg(?:etable)?|paneer) (?:dum )?biryani$/, 'veg-biryani', 'plant'],
  [/^(?:mild )?(?:south indian |veg(?:etable)? )thali$/, 'thali', 'plant'],
  [/^sprouts? chaat$/, 'chaat', 'plant'],
  [/^(?:kerala )?grilled (?:prawns?|shrimp)$/, 'seafood', 'meat'],
  [/^(?:aloo |veg )?samosas?$/, 'street-food', 'plant'],
  [/^gulab jamuns?$/, 'dessert', 'plant'],
  [/^(?:mysore |mild |spicy )?masala dosa$/, 'south-indian', 'plant'],
  [/^(?:veg(?:etable)? )hakka noodles$/, 'noodles', 'plant'],
]
const cuisinePhotos: Record<string, string> = {
  biryani: 'veg-biryani',
  healthy: 'chaat',
  seafood: 'seafood',
  'street food': 'street-food',
  desserts: 'dessert',
  'south indian': 'south-indian',
  chinese: 'noodles',
  'north indian': 'indian-table',
}

export function foodImage(dish: string, cuisine?: string, diet?: 'veg' | 'egg' | 'nonveg', venue = false) {
  if (venue) {
    const scene = cuisine && cuisinePhotos[cuisine.toLowerCase()]
    return scene ? '/food/' + scene + '.webp' : undefined
  }
  const name = dish.toLowerCase().replace(/\s*\((?:special|regular)\)$/, '').trim()
  const match = dishPhotos.find(([pattern]) => pattern.test(name))
  if (!match || diet === 'egg' || (match[2] === 'meat' && diet === 'veg')
    || (match[2] === 'plant' && diet === 'nonveg')) return undefined
  return '/food/' + match[1] + '.webp'
}
