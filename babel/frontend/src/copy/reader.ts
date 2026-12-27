export const READER = {
  title: 'Reader',
  back: 'Back',
  arriving: (title: string) => `Opening ${title}`,
  asText: 'Read as text',
  lost: 'The book did not arrive',
  unreadable: 'This book cannot be opened here',
  failed: 'The reader cannot run in this browser',
  again: 'Try again',
  open: 'Open file',
  download: 'Download',
  tooMuch: 'Your notes in this book are too large for your account. They stay in this browser.',
  read: (title: string) => `Read ${title}`,
}
