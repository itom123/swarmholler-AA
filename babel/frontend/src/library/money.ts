const CENT = 0.01

const written = (amount: number, whole: (cents: number) => number) => (amount > 0 && amount < CENT ? '<$0.01' : `$${(whole(amount * 100) / 100).toFixed(2)}`)

export const moneyLeft = (amount: number) => written(amount, (cents) => Math.floor(cents + 1e-6))
export const moneySpent = (amount: number) => written(amount, Math.round)
