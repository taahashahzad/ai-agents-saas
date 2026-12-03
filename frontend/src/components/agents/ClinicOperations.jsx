import BookingOperations from './BookingOperations';

const CLINIC = {
  category: 'clinic',
  title: 'Clinic appointments',
  enableLabel: 'Accept website appointments',
  resources: 'Providers',
  resource: 'Provider',
  description: 'Specialty',
  addResource: 'Add provider',
  slots: 'Appointment times',
  records: 'Confirmed appointments',
};

export default function ClinicOperations(props) {
  return <BookingOperations {...props} labels={CLINIC} />;
}
