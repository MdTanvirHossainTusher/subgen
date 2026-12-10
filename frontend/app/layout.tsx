import type { Metadata, Viewport } from "next";
import Footer from "@/components/Footer";
import TopBar from "@/components/TopBar";
import { SessionProvider } from "@/lib/session";
import "./globals.css";

export const metadata: Metadata = {
  title: "SubGen — English subtitles for any video",
  description: "Generate English .srt subtitle files for many videos at once with the latest Gemini and OpenAI speech models.",
  applicationName: "SubGen",
  openGraph: { title: "SubGen", description: "English subtitles for any video.", type: "website" },
};

export const viewport: Viewport = { themeColor: "#e9eaee", width: "device-width", initialScale: 1 };

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <SessionProvider>
          <a className="skip" href="#content">Skip to content</a>
          <TopBar />
          <div id="content" className="page">{children}</div>
          <Footer />
        </SessionProvider>
      </body>
    </html>
  );
}
