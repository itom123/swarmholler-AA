import { toast } from '@/app/toast'
import { AD } from '@/copy/admin'
import { actions, useStore, type Settings } from '@/proto/store'
import { NumberSetting, Panel, Rows, SwitchRow } from '@/ui/kit'

const ST = AD.settings
type Switches = 'registrationOpen' | 'emailVerification' | 'llmEnabled'
type Numbers = 'maxFileMiB' | 'quotaGiB' | 'inviteDays' | 'resetMinutes' | 'softDeleteDays' | 'rejectCooldownDays' | 'workerConcurrency'

const NUMBERS: Record<Numbers, { label: string; unit?: string; least: number; most: number; never?: string }> = {
  maxFileMiB: { label: ST.uploadLimit, unit: 'MiB', least: 1, most: 10240 },
  quotaGiB: { label: ST.memberQuota, unit: 'GiB', least: 1, most: 10240 },
  softDeleteDays: { label: ST.softDelete, unit: 'days', least: 0, most: 365, never: ST.never },
  inviteDays: { label: ST.invitationExpiry, unit: 'days', least: 1, most: 365 },
  rejectCooldownDays: { label: ST.cooldown, unit: 'days', least: 0, most: 365, never: ST.atOnce },
  resetMinutes: { label: ST.resetExpiry, unit: 'min', least: 5, most: 10080 },
  workerConcurrency: { label: ST.concurrency, least: 1, most: 4 },
}

const save = (patch: Partial<Settings>) => actions.saveSettings(patch).then(() => void toast.success(ST.saved), (failure: Error) => void toast.error(failure.message))

export function NumberOf({ name }: { name: Numbers }) {
  const saved = useStore((s) => s.settings[name])
  return <NumberSetting name={name} saved={saved} onSave={(value) => save({ [name]: value })} {...NUMBERS[name]} />
}

export function SwitchOf({ name, label, disabled }: { name: Switches; label: string; disabled?: boolean }) {
  const saved = useStore((s) => s.settings[name])
  return <SwitchRow label={label} checked={saved} disabled={disabled} onChange={(on) => void save({ [name]: on })} />
}

export function SettingsPage() {
  return (
    <div className="pair pair--top">
      <Panel title={ST.access}>
        <Rows>
          <SwitchOf name="registrationOpen" label={ST.registrationOpen} />
          <SwitchOf name="emailVerification" label={ST.emailVerification} />
          <NumberOf name="inviteDays" />
          <NumberOf name="rejectCooldownDays" />
          <NumberOf name="resetMinutes" />
        </Rows>
      </Panel>
      <Panel title={ST.storage}>
        <Rows>
          <NumberOf name="maxFileMiB" />
          <NumberOf name="quotaGiB" />
          <NumberOf name="softDeleteDays" />
        </Rows>
      </Panel>
    </div>
  )
}
