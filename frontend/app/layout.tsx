import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "SubGen — English subtitles for any video",
  description:
    "Generate an English .srt subtitle file for any movie or video using Gemini Flash.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
