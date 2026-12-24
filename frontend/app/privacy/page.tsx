import { GuidePage } from '../../components/GuidePage';
import { pageMetadata } from '../../lib/site';

export const metadata = pageMetadata('/privacy', 'Privacy | Tally', 'Where Tally stores form data, what it encrypts, and how deletion works.');

const sections = [
  {
    id: 'local',
    title: 'Where data goes',
    content: <>
      <p>Tally collects no analytics. If you configure your own OCR command, check that it processes files locally.</p>
      <p>Retained data lives in <code>.tally-data/</code> by default. Set <code>TALLY_DATA_DIR</code> to put it on an encrypted disk. Keep access limited to approved reviewers.</p>
      <p>If another device can reach Tally, set an access token to protect API routes. Everyone who uses the workspace shares that token.</p>
    </>,
  },
  {
    id: 'retention',
    title: 'What Tally keeps',
    content: <>
      <p>Tally deletes uploaded source images when you finish reviewing the batch. Encrypted field values and review history stay until you delete the batch.</p>
      <table className="guide-table">
        <thead><tr><th scope="col">Data</th><th scope="col">Kept until</th></tr></thead>
        <tbody>
          <tr><th scope="row">Uploaded scans</th><td>Review finishes</td></tr>
          <tr><th scope="row">Field values and review history</th><td>You delete the batch</td></tr>
          <tr><th scope="row">Review time, kept in your browser</th><td>You delete the batch</td></tr>
          <tr><th scope="row">Layouts you add, with their blank pages</th><td>You delete the layout</td></tr>
          <tr><th scope="row">Sample batches</th><td>You delete them or stop Tally</td></tr>
          <tr><th scope="row">Downloaded spreadsheets</th><td>You delete the files yourself</td></tr>
        </tbody>
      </table>
      <p>The built-in sample stays in memory and disappears when you delete it or stop Tally. Older batches keep the retention setting they were created with; their setting is shown in review.</p>
    </>,
  },
  {
    id: 'encryption',
    title: 'What Tally encrypts',
    content: <>
      <p>Tally encrypts retained field values and review history using a key in the local data folder. Retained uploads require a working key.</p>
      <p>Source images and the blank pages of your layouts are ordinary files, so upload an unfilled copy. An exported layout file contains the blank page and field names, with no answers. Protect them with an encrypted system disk and a restricted data folder. Keep the computer secure while reviewing forms.</p>
    </>,
  },
  {
    id: 'deletion',
    title: 'What deletion covers',
    content: <>
      <p>Delete a form from review or a batch from the workspace. Tally removes its retained images and overwrites deleted database rows.</p>
      <p>Delete downloaded spreadsheets, backups, screenshots, and other copies separately. Tally has no timed deletion policy.</p>
    </>,
  },
];

export default function PrivacyPage() {
  return <GuidePage title="Privacy & data handling" intro="Tally’s built-in text recognition runs on your computer." sections={sections} next={{ href: '/help', label: 'Read the help guide' }} />;
}
