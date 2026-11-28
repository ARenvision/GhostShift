export function Placeholder({ title }: { title: string }) {
  return (
    <section className="view-title-block" aria-labelledby="view-title">
      <h2 id="view-title" className="view-title">{title}</h2>
      <p>Coming in a later task.</p>
    </section>
  );
}
