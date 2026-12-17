const paths = [
  'M14 3H5v18h14v-9M9 14l1-4 9-9 3 3-9 9-4 1ZM9 17h6',
  'M12 6Q8 3 2 5v14q5-2 10 1 5-3 10-1V5q-5-2-10 1v14',
  'M3 4h18v13H3zM12 17v4m-4 0h8M10 8l5 2.5-5 2.5Z',
  'M10 18V6l11-3v12M10 18a3.5 2.5 0 1 1-7 0 3.5 2.5 0 1 1 7 0M21 15a3.5 2.5 0 1 1-7 0 3.5 2.5 0 1 1 7 0',
];

export function StarterIcon({ index }: { index: number }) {
  return <svg aria-hidden="true" className="starter-icon" viewBox="0 0 24 24"><path d={paths[index]} /></svg>;
}
