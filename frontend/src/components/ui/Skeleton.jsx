import React from "react";

export function SkeletonList({ count = 3, height = 74 }) {
  return (
    <div className="skeleton-stack" aria-busy="true" aria-label="Loading content">
      {Array.from({ length: count }).map((_, idx) => (
        <div key={idx} className="skeleton" style={{ height: `${height}px` }} />
      ))}
    </div>
  );
}
