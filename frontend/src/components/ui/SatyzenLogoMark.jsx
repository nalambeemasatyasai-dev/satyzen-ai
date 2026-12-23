import React from "react";

export function SatyzenLogoMark({ size = 30 }) {
  const gradId = React.useId();
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 36 36"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      aria-hidden="true"
    >
      <defs>
        <linearGradient id={gradId} x1="4" y1="4" x2="32" y2="32" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#7C3AED" />
          <stop offset="100%" stopColor="#4F46E5" />
        </linearGradient>
      </defs>
      <circle cx="18" cy="18" r="15.5" fill={`url(#${gradId})`} />
      <path
        d="M22.8 12.2C21.3 10.9 19.3 10.3 17.2 10.6C14.1 11 12.1 13.1 12.4 15.5C12.7 17.7 14.8 18.6 18.1 19.2C21.2 19.7 22.8 20.7 22.6 22.6C22.4 24.4 20.4 25.6 17.7 25.5C15.6 25.4 13.9 24.5 12.6 23.2"
        stroke="#FFFFFF"
        strokeWidth="3.1"
        strokeLinecap="round"
      />
    </svg>
  );
}
