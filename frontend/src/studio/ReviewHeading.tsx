import { Icon } from './ui';

export function ReviewHeading({
  ready,
  title,
  sub,
}: {
  ready: boolean;
  title: string;
  sub: string;
}) {
  return (
    <div className={'reviewBanner ' + (ready ? '' : 'attention')}>
      <span>
        <Icon name={ready ? 'shield' : 'alert'} size={24} />
      </span>
      <div>
        <h3>{title}</h3>
        <p>{sub}</p>
      </div>
    </div>
  );
}
