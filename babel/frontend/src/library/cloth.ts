export const CLOTHS = ['#2c4a75', '#8a3a41', '#35675a', '#a67a2f', '#67457a', '#505c6c', '#a9573c', '#2e7680']

export const clothOf = (hue: number) => Math.floor((hue % 360) / 45)
