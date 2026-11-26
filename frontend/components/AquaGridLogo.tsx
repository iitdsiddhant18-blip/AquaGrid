interface AquaGridLogoProps {
  className?: string;
}

export default function AquaGridLogo({ className = "h-9 w-9" }: AquaGridLogoProps) {
  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      fill="none"
      className={className}
      aria-hidden="true"
    >
      <rect width="64" height="64" rx="16" fill="#171615" />
      <path
        d="M32 11C32 11 16 29.2 16 40.2C16 49.0366 23.1634 56 32 56C40.8366 56 48 49.0366 48 40.2C48 29.2 32 11 32 11Z"
        stroke="#FAF8F4"
        strokeWidth="3"
        strokeLinejoin="round"
      />
      <line
        x1="25"
        y1="39"
        x2="32"
        y2="31"
        stroke="#A6C5ED"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
      <line
        x1="39"
        y1="39"
        x2="32"
        y2="31"
        stroke="#A6C5ED"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
      <line
        x1="25"
        y1="39"
        x2="39"
        y2="39"
        stroke="#EED2A5"
        strokeWidth="2.5"
        strokeLinecap="round"
      />
      <circle cx="32" cy="31" r="3.2" fill="#A6C5ED" />
      <circle cx="25" cy="39" r="3.2" fill="#EED2A5" />
      <circle cx="39" cy="39" r="3.2" fill="#C7A6EE" />
    </svg>
  );
}
