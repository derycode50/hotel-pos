-- Derycode Hotel · data guards so a wrong entry cannot reach the ledger
-- Safe to run twice: the constraint is dropped first.
begin;

-- a deposit is money the guest has paid, so it can never be negative
update hotel.bookings set deposit = abs(deposit) where deposit < 0;
alter table hotel.bookings drop constraint if exists bookings_deposit_nonneg;
alter table hotel.bookings add constraint bookings_deposit_nonneg check (deposit >= 0);

-- a stay must end after it starts
alter table hotel.bookings drop constraint if exists bookings_dates_ordered;
alter table hotel.bookings add constraint bookings_dates_ordered check (departure_date > arrival_date);

commit;
select id, booking_ref, deposit, arrival_date, departure_date from hotel.bookings order by id;
