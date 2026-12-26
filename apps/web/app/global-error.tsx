"use client";

import ErrorScreen from "./error";
import "./globals.css";

/** Replaces the framework's fallback for a crash of the layout itself, which follows the system's light or dark setting. */
export default function GlobalError(props: { error: Error; reset: () => void }) {
  return <html lang="en"><body><ErrorScreen {...props} /></body></html>;
}
