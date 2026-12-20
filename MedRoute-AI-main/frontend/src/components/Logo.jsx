// Original minimal mark: location pin + medical cross. No text.
export default function Logo({ className = 'h-8 w-8' }) {
  return (
    <svg className={className} viewBox="0 0 32 32" role="img" aria-label="Logo" xmlns="http://www.w3.org/2000/svg">
      <path d="M16 30s10-8.6 10-16.5A10 10 0 0 0 6 13.5C6 21.4 16 30 16 30z" fill="#0369a1" />
      <path d="M16 8.5v10M11 13.5h10" stroke="#fff" strokeWidth="3" strokeLinecap="round" />
    </svg>
  )
}
