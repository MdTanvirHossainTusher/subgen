export const metadata = { title: "Privacy — SubGen" };

export default function PrivacyPage() {
  return (
    <main className="narrow prose">
      <h1 className="page-title">Privacy Policy</h1>
      <p className="muted">Last updated: December 2026</p>
      <h2>What we store</h2>
      <ul>
        <li><strong>Account:</strong> your email, optional name, a salted hash of your password (Argon2), and — if you sign in with Google or GitHub — that provider&apos;s account id.</li>
        <li><strong>Videos:</strong> deleted as soon as the subtitles are generated. If a job fails, its video is kept for at most 24 hours so you can retry, then deleted.</li>
        <li><strong>Subtitles:</strong> your .srt files and job history are kept in your account until you remove them or delete your account.</li>
        <li><strong>API keys you paste:</strong> encrypted, attached only to your jobs, and erased when each job ends. Never logged.</li>
        <li><strong>Payments:</strong> handled by Stripe. We store your Stripe customer id and subscription status, never your card.</li>
      </ul>
      <h2>Who processes your audio</h2>
      <p>Audio is sent to the transcription provider of the model you choose (Google Gemini or OpenAI), under that provider&apos;s terms. With your own key, your account with them applies.</p>
      <h2>Cookies</h2>
      <p>One essential, httpOnly session cookie keeps you signed in. No tracking or advertising cookies.</p>
      <h2>Your rights</h2>
      <p>You can delete your account and all its data at any time from the Account page.</p>
    </main>
  );
}
