const kinds = ['create', 'lesson', 'grade', 'stage'] as const;

export default function TaskIllustration({ task }: { task: number }) {
  return (
    <span className={'task-art art-' + kinds[task]} aria-hidden="true">
      <span className="mini-sheet">
        <i />
        <i />
        <i />
      </span>
      <span className="mini-tool" />
    </span>
  );
}
