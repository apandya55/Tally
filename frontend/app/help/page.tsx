import { GuidePage } from '../../components/GuidePage';
import { ReviewKeys } from '../../components/ReviewKeys';
import { LOCAL_SETUP_COMMANDS, LOCAL_WORKSPACE_URL, pageMetadata, REPOSITORY_URL } from '../../lib/site';

export const metadata = pageMetadata('/help', 'Help | Tally', 'Set up Tally, review a sample batch, and export forms to a spreadsheet.');

const sections = [
  {
    id: 'start', title: 'Your first batch',
    content: <ol>
      <li><a href="#layouts">Add your own form</a>, or print a built-in one: <a href="/forms/pantry_intake.pdf">Pantry intake</a>, <a href="/forms/event_signin.pdf">Event sign-in</a>, or <a href="/forms/survey_8q.pdf">8-question survey</a>. Have people fill in printed copies.</li>
      <li>Scan at 200 to 300 DPI when you can. Upload PDF, PNG, JPG, or WebP files up to 15 MB each and 100 MB per batch. iPhone HEIC photos work on a Mac. On other computers, convert them to JPG first. You can also try <strong>Practice with sample forms</strong> in the workspace.</li>
      <li>Drop the files anywhere on the workspace. Tally works out which form each page is and starts reading. A mixed stack becomes one batch per form. If it doesn’t know a page, pick the form or add a blank copy of it.</li>
      <li>Check one sheet at a time. Tally’s reading sits under the handwriting, and a <strong>?</strong> marks each answer it isn’t sure of. Press Enter to accept the marked ones, or type over them. Look over the rest too, because saving the sheet approves them.</li>
      <li>If an answer is the same on the whole stack, such as an event name, choose <strong>Same on every sheet</strong>. Tally fills it in on the others and still shows it to you.</li>
      <li>Download Excel or CSV when the last sheet is saved, or choose <strong>Copy rows</strong> and paste under the last row of a spreadsheet you already keep. The file has one row per form, with answers in the order of the form. Sign-in sheets get one row per person, and empty lines are skipped. Volunteer or donor software often wants names in two columns, so you can add First Name and Last Name. Check those two columns for people with two last names or a middle name. Use Excel to keep leading zeros in ZIP codes.</li>
    </ol>,
  },
  {
    id: 'layouts', title: 'Add your own form',
    content: <>
      <ol>
        <li>In the workspace, choose <strong>Add a layout</strong> and pick a blank copy as a PDF, PNG, JPG, or WebP. The PDF you print from works best.</li>
        <li>Check that each box covers the space where people write, or the printed square for a checkbox. Move and resize boxes by dragging. Draw a missing one on empty paper, or choose <strong>Add field</strong>.</li>
        <li>Check the names and types. Names become spreadsheet columns. Use Count for one to three digits and Number or ID for longer ones.</li>
        <li>Choose <strong>Save layout</strong>, then upload filled copies. Forms with several pages need one layout per page.</li>
      </ol>
      <p>On a form you add, every written answer starts with a <strong>?</strong>, so you accept each one yourself. After a few batches, if the readings hold up, edit the layout and turn on <strong>Only ask about answers Tally is unsure of</strong>.</p>
      <p>Use <strong>Export</strong> to save a layout as one file, then add that file on another computer. Use an unfilled copy for the blank, because Tally keeps it until you delete the layout.</p>
    </>,
  },
  {
    id: 'resume', title: 'Resume, undo, and delete',
    content: <>
      <p>Tally saves each sheet in the background when you choose <strong>Save sheet</strong>. Open a batch from the workspace to pick up at the next unchecked sheet. <strong>Undo</strong> takes back your last answer, or the last sheet you saved. To change an older sheet, open the sheet list at the top right.</p>
      <p>Tally deletes source images when you finish reviewing the batch. Reviewed values stay until you delete the batch. Sample batches disappear when Tally stops. Delete downloaded spreadsheets separately.</p>
    </>,
  },
  {
    id: 'keyboard', title: 'Keyboard controls',
    content: <>
      <p>On the review screen, the next answer to check starts selected, so typing replaces it.</p>
      <ReviewKeys />
      <p>On a Mac, Alt is the Option key. Suggestions include answers you checked on earlier sheets, and they narrow as you type.</p>
      <p>When editing a layout, arrow keys move the focused box, Shift and arrow keys resize it, Delete removes it, and Enter opens its name.</p>
    </>,
  },
  {
    id: 'setup', title: 'Install and run locally',
    content: <>
      <p>On a Mac with an Apple chip, <a href="/#install">download Tally</a>, unzip it, and double-click <strong>Start Tally</strong>. The rest of this section is for other computers and for developers.</p>
      <p>Install Python 3.12+, Node.js 20.9+, and Git on macOS or Linux, then run these lines once. They download the <a href={REPOSITORY_URL}>source from GitHub</a>, build the browser files, and start Tally.</p>
      <pre className="setup-commands" aria-label="Setup commands">{LOCAL_SETUP_COMMANDS.split('\n').map(line => <span className="cmd-line" key={line}>{line}</span>)}</pre>
      <p>Open <code>{LOCAL_WORKSPACE_URL}</code>. After the first time, <code>./dev.sh</code> is enough.</p>
      <details className="guide-more">
        <summary>Docker, Linux, and other settings</summary>
        <ul>
          <li>With Docker, including Docker Desktop on Windows, run <code>docker compose up --build</code> and open the same address.</li>
          <li>If port 8000 is busy, use <code>PORT=8010 ./dev.sh</code> and open port 8010.</li>
          <li>On a Mac, Tally uses Apple Vision for text if the Xcode command line tools are installed. Without Vision, Tally misread 30% of word fields on simulated pages on a Mac. Linux has no built-in word list to help, so expect more mistakes there.</li>
          <li>Tesseract is an optional fallback for text. Install it with <code>brew install tesseract</code> on macOS or <code>sudo apt-get install tesseract-ocr</code> on Debian or Ubuntu.</li>
          <li>By default, Tally is set up for one computer and one workspace. If the operator sets <code>TALLY_ACCESS_TOKEN</code>, the workspace asks you for that shared token.</li>
        </ul>
      </details>
      <p>If an upload fails, the message under the upload box says why. For unreadable scans, delete the failed form and upload a clearer image. After a timeout, check Batches before uploading again.</p>
    </>,
  },
  {
    id: 'data', title: 'Using organizational data',
    content: <p>Before using real organizational data, agree on who may access it, the approved computer and export destination, and when to delete it. <a href="/privacy">Read the data handling details</a>.</p>,
  },
];

export default function HelpPage() {
  return <GuidePage title="Help & setup" intro="Install Tally and review your first batch." sections={sections} next={{ href: '/app', label: 'Open the workspace' }} />;
}
