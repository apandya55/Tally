import { GuidePage } from '../../components/GuidePage';
import { LOCAL_SETUP_COMMANDS, LOCAL_WORKSPACE_URL, pageMetadata, REPOSITORY_URL } from '../../lib/site';

export const metadata = pageMetadata('/help', 'Help | Tally', 'Set up Tally, review a sample batch, and export forms to a spreadsheet.');

const sections = [
  {
    id: 'start', title: 'Your first batch',
    content: <ol>
      <li><a href="#layouts">Add your own form</a>, or print a built-in one: <a href="/forms/pantry_intake.pdf">Pantry intake</a>, <a href="/forms/event_signin.pdf">Event sign-in</a>, or <a href="/forms/survey_8q.pdf">8-question survey</a>. Have people fill in printed copies.</li>
      <li>Scan at 200 to 300 DPI when you can. Upload PDF, PNG, JPG, or WebP files up to 15 MB each and 100 MB per batch. iPhone HEIC photos work on a Mac. On other computers, convert them to JPG first. You can also try <strong>Practice with sample forms</strong> in the workspace.</li>
      <li>Select the matching layout in the workspace. Use one layout per batch. If you pick the wrong one, Tally tells you and can read the pages again.</li>
      <li>Start with the quick check, which shows one form’s high-confidence values beside their handwriting. Select any that look wrong to set them aside, then confirm the rest together.</li>
      <li>Check the remaining fields one at a time. Confirm the value, save a correction, or mark it blank or illegible. Expect to correct many names and addresses.</li>
      <li>Download CSV or Excel when the review is complete. Both contain one row per form, with answers in the order of the form. Sign-in sheets get one row per person, and empty lines are skipped. Volunteer or donor software often wants names in two columns, so you can add First Name and Last Name. Check those two columns for people with two last names or a middle name. Choose <strong>Add review details</strong> if you need a record of how each answer was checked. Use Excel to keep leading zeros in ZIP codes.</li>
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
      <p>Fields on your layouts are reviewed one at a time at first. Once you trust the suggestions, edit the layout and turn on <strong>Use the quick check</strong>.</p>
      <p>Use <strong>Export</strong> to save a layout as one file, then add that file on another computer. Use an unfilled copy for the blank, because Tally keeps it until you delete the layout.</p>
    </>,
  },
  {
    id: 'resume', title: 'Resume, undo, and delete',
    content: <>
      <p>Tally saves each decision as you go. Open a batch from Workspace to pick up where you left off. Select <strong>Undo last decision</strong> to take back your latest change.</p>
      <p>Tally deletes source images when you finish reviewing the batch. Reviewed values stay until you delete the batch. Sample batches disappear when Tally stops. Delete downloaded spreadsheets separately.</p>
    </>,
  },
  {
    id: 'keyboard', title: 'Keyboard controls',
    content: <ul>
      <li>Use Tab and Shift+Tab to move between controls. Enter or Space activates a button.</li>
      <li>The suggestion starts selected, so typing replaces it. Press Enter to confirm it or save an edited value.</li>
      <li>Alt+Shift+N moves to the next pending field. Alt+Shift+U undoes the latest decision. Alt+Shift+B marks blank and Alt+Shift+I marks illegible.</li>
      <li>When editing a layout, arrow keys move the focused box, Shift and arrow keys resize it, Delete removes it, and Enter opens its name.</li>
      <li>Open the field queue to revisit a saved decision. Use View full form for more context.</li>
    </ul>,
  },
  {
    id: 'setup', title: 'Install and run locally',
    content: <>
      <p>Uploads, OCR, saved batches, and exports require the local Python service.</p>
      <p>Install Python 3.12+, Node.js 20.9+, and Git on macOS or Linux. The commands below download the <a href={REPOSITORY_URL}>source from GitHub</a>, build the browser files, and start Tally.</p>
      <pre className="setup-commands" aria-label="Setup commands">{LOCAL_SETUP_COMMANDS.split('\n').map(line => <span className="cmd-line" key={line}>{line}</span>)}</pre>
      <p>Open <code>{LOCAL_WORKSPACE_URL}</code>. Node is needed to build the browser files; subsequent runs use <code>./dev.sh</code>. Python setup installs dependencies from the package registry. If port 8000 is busy, use <code>PORT=8010 ./dev.sh</code> and open port 8010. With Docker (including Docker Desktop on Windows), run <code>docker compose up --build</code> and open the same address.</p>
      <p>Tally includes a number recognizer for macOS and Linux. On a Mac, it uses Apple Vision for text if the Xcode command line tools are installed. Without Vision, expect to correct about half the word fields.</p>
      <p>Tesseract is an optional fallback for text. Install it with <code>brew install tesseract</code> on macOS or <code>sudo apt-get install tesseract-ocr</code> on Debian or Ubuntu.</p>
      <p>If an upload fails, check the inline error. For unreadable scans, delete the failed form and upload a clearer image. After a timeout, check Batches before uploading again.</p>
      <p>By default, Tally is set up for one computer and one workspace. If the operator sets <code>TALLY_ACCESS_TOKEN</code>, the workspace asks you for that shared token.</p>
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
