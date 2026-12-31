const reviewKeys: [keys: string[], does: string][] = [
  [['Enter'], 'Accept this answer and go to the next one to check'],
  [['Shift', 'Enter'], 'Accept the rest of this line'],
  [['↓'], 'Try the next suggestion. ↑ goes back'],
  [['Tab'], 'Go to the next box. Add Shift to go back'],
  [['Space'], 'Check or uncheck a checkbox'],
  [['Esc'], 'Put back what Tally read'],
  [['Alt', '1'], 'Pick a suggestion, 1 to 3'],
  [['Alt', 'Shift', 'I'], 'Can’t read it'],
  [['Alt', 'Shift', 'S'], 'Same on every sheet'],
  [['Alt', 'Shift', 'N'], 'Next answer to check'],
  [['Alt', 'Shift', 'U'], 'Undo'],
  [['Alt', 'Shift', 'P'], 'Previous sheet'],
];

/** The review keys, for the review screen's menu and the help page. */
export function ReviewKeys() {
  return <dl className="review-keys">
    {reviewKeys.map(([keys, does]) => <div key={does}>
      <dt>{keys.map(key => <kbd key={key}>{key}</kbd>)}</dt><dd>{does}</dd>
    </div>)}
  </dl>;
}
