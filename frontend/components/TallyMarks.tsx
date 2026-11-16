/** Progress in tally marks. Four lines then a cross, blue ones were reviewed. */
export function TallyMarks({ done, total }: { done: number; total: number }) {
  const groups = Array.from({ length: Math.ceil(total / 5) }, (_, group) => Array.from({ length: Math.min(5, total - group * 5) }, (_, index) => group * 5 + index));
  return <div className="marks" aria-hidden="true">
    {groups.map((group, index) => <span className="tally-group" key={index}>
      {group.map((position, slot) => <span key={position} className={`tally-mark${position < done ? ' on' : ''}${slot === 4 ? ' cross' : ''}`} />)}
    </span>)}
  </div>;
}
