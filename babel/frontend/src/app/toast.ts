/** The page's one toast queue. Rendered once by Shell; call `toast(...)`, `toast.success(...)`, `toast.error(...)` anywhere. */
import { createToaster } from '@/components/liquid-glass/glass-toast'

export const toast = createToaster()
