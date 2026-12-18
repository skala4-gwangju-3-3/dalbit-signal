-- 0098 되돌리기: 모든 구역을 임시값 '한 블록'으로.
update app.zones z
   set residential_adjacency = 'one_block',
       adjacency_note = case when z.id in ('CS-1','KM-1','SB-1','SM-1','SO-1','SR-1')
         then '임시값. 경계·인접도는 지도를 보고 다시 정한다' else '임시값. DT 작업에서 지도를 보고 다시 정한다' end
 where z.id in ('CD-1', 'CD-2', 'CD-3', 'CD-4', 'CS-1', 'GR-1', 'GR-2', 'GR-3', 'GR-4', 'KD-1', 'KD-2', 'KD-3', 'KD-4', 'KM-1', 'SB-1', 'SD-1', 'SD-2', 'SD-3', 'SD-4', 'SM-1', 'SO-1', 'SR-1', 'SS-1', 'SS-2', 'SS-3', 'SS-4');
