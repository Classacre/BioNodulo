#!/usr/bin/env perl
# pxf2bff 2.0.0 reads only a top-level "phenopacket" object (and "interpretation").
# Any other layout gives a record without id, sex, diseases or features, and exit 0.
use strict;
use warnings;
use JSON::PP;

for my $file (@ARGV) {
    open my $handle, '<:raw', $file or die "cannot read $file: $!\n";
    local $/;
    my $data = JSON::PP->new->utf8->decode( scalar <$handle> );
    die "$file has no top-level 'phenopacket' object. pxf2bff 2.0.0 reads only the RD-Connect export "
      . "layout, not a plain GA4GH Phenopacket.\n"
      unless ref $data eq 'HASH' && ref $data->{phenopacket} eq 'HASH';
}
