import assert from 'node:assert/strict'
import test from 'node:test'
import { foodImage } from '../src/lib/presentation.ts'

test('matches dishes by name and reserves cuisine illustrations for venue cards', () => {
  assert.equal(foodImage('Butter Chicken (Special)', 'North Indian', 'nonveg'), '/food/butter-chicken.webp')
  assert.equal(foodImage('Chettinad Chicken', 'South Indian', 'nonveg'), '/food/chettinad-chicken.webp')
  assert.equal(foodImage('Pani Puri', 'Street Food', 'veg'), '/food/pani-puri.webp')
  assert.equal(foodImage('Chicken 65', 'South Indian', 'nonveg'), undefined)
  assert.equal(foodImage('', 'South Indian', undefined, true), '/food/south-indian.webp')
})

test('keeps photos specific to the named dish and consistent with dietary labels', () => {
  assert.equal(foodImage('Veg Dum Biryani (Special)', undefined, 'veg'), '/food/veg-biryani.webp')
  assert.equal(foodImage('Chicken Biryani', undefined, 'nonveg'), '/food/biryani.webp')
  for (const dish of ['Egg Biryani', 'Mutton Biryani', 'Prawn Biryani', 'Chicken Hakka Noodles']) {
    assert.equal(foodImage(dish, undefined, 'nonveg'), undefined)
  }
  assert.equal(foodImage('Butter Chicken', undefined, 'veg'), undefined)
  assert.equal(foodImage('Chettinad Chicken', undefined, 'veg'), undefined)
  assert.equal(foodImage('Pepperoni Pizza', undefined, 'nonveg'), undefined)
  assert.equal(foodImage('Margherita Pizza', undefined, 'veg'), '/food/pizza.webp')
  assert.equal(foodImage('Paneer Tikka Masala', undefined, 'veg'), undefined)
  assert.equal(foodImage('Butter Chicken', 'South Indian', 'veg', true), '/food/south-indian.webp')
})
