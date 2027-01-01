export const GUIDE = {
  steps: 'Steps',
  next: 'Next',
  done: 'Done',
  on: { tab: 'On', title: 'Index is on', text: 'It searches the catalogue of this library.' },
  deep: { tab: 'Glowing', title: 'Press it again: Index glows', text: 'It searches the Deep Index too, for books this library does not have yet. One search costs about 1¢.' },
  off: { tab: 'Off', title: 'Press it again: Index is off', text: 'The other sources continue to search.' },
  budget: { tab: 'Budget', title: 'You have {limit} a day', text: 'Your account shows what is left. The budget starts again at {time}.' },
} as const
