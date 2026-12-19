import Input from '../Input';

const weekdays = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];

export default function DoctorHoursFields({ hours, timezone, onChange, label = 'Weekly availability at the clinic' }) {
  function toggle(weekday, checked) {
    onChange(checked
      ? [...hours, { weekday, start: '09:00', end: '17:00' }]
      : hours.filter((day) => day.weekday !== weekday));
  }

  function edit(weekday, field, value) {
    onChange(hours.map((day) => day.weekday === weekday ? { ...day, [field]: value } : day));
  }

  return <fieldset className="space-y-2">
    <legend className="text-sm font-semibold text-slate-900">{label}</legend>
    <p className="text-sm text-slate-500">Choose working days and set their hours in {timezone}.</p>
    <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 px-3">
      {weekdays.map((name, weekday) => {
        const day = hours.find((entry) => entry.weekday === weekday);
        return <div key={name} className="grid items-center gap-2 py-2 sm:grid-cols-[8rem_1fr]">
          <label className="flex items-center gap-2 text-sm text-slate-700">
            <input type="checkbox" checked={Boolean(day)} onChange={(event) => toggle(weekday, event.target.checked)} />
            {name}
          </label>
          {day && <div className="grid grid-cols-2 gap-2">
            <Input id={`${label.replaceAll(" ", "-")}-${weekday}-start`} label="Start" aria-label={`${name} start time`} type="time" required
              value={day.start.slice(0, 5)} onChange={(event) => edit(weekday, 'start', event.target.value)} />
            <Input id={`${label.replaceAll(" ", "-")}-${weekday}-end`} label="End" aria-label={`${name} end time`} type="time" required
              value={day.end.slice(0, 5)} onChange={(event) => edit(weekday, 'end', event.target.value)} />
          </div>}
        </div>;
      })}
    </div>
  </fieldset>;
}
