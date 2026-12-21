export default function Card({ children, className = '', padded = true }) {
  return (
    <div
      className={`min-w-0 rounded-xl border border-slate-200 bg-white ${padded ? 'p-4 sm:p-6' : ''} ${className}`}
    >
      {children}
    </div>
  );
}
