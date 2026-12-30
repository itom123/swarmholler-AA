import { T } from '@/library/copy'
import type { Names, Vault } from '@/library/found'
import type { FoundDetails } from '@/library/found-name'

export function HereChip({ vault, names, details }: { vault?: Vault; names: Names; details: FoundDetails }) {
  const here = vault && vault.place(names).at !== 'here' ? vault.here(names, details) : null
  return here && <li className="chip chip--file">{T.vault.here[here]}</li>
}
