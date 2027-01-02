import type { ArrivalError } from '@/proto/store'

export const ARRIVAL: Record<ArrivalError, string> = {
  no_downloads_left: 'No downloads left today',
  not_found: 'This file was not found',
  no_space: 'Your vault is full',
  too_large: 'This file is too large',
  unreadable: 'This file cannot be read',
  off: 'Downloads are turned off',
  interrupted: 'The download was interrupted',
  unavailable: 'The source did not answer',
  silent: 'Nobody sent this file',
  poor: 'No good copy was found',
}
