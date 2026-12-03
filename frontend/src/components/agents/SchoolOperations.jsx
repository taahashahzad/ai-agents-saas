import BookingOperations from './BookingOperations';

const SCHOOL = {
  category: 'school',
  title: 'School admissions visits',
  enableLabel: 'Accept website admissions visits',
  resources: 'Visit types',
  resource: 'Visit type',
  description: 'Campus or visit details',
  addResource: 'Add visit type',
  slots: 'Admissions visit times',
  records: 'Confirmed admissions visits',
  capacity: 'Visitor groups per slot',
};

export default function SchoolOperations(props) {
  return <BookingOperations {...props} labels={SCHOOL} />;
}
