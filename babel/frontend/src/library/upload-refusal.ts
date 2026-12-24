export function uploadRefusal(data: any): string | undefined {
  const reason = typeof data?.error === 'string' ? data.error : data?.error?.code
  return ({ file_too_large: 'too_large', quota_exceeded: 'quota', unsupported_type: 'bad_type' } as Record<string, string>)[reason] ?? reason
}
