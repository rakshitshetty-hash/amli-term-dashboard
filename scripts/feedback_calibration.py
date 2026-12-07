W={'H':30,'K':15,'C':5,'F':15,'V':20,'R':10,'B':5}
tot=lambda g: round(sum(W[k]*g[k] for k in W)/100)
win={ # name: (H,K,C,F,V,R,B), CPQQG
 'Navratri dandiya (Hindi)':((90,80,100,35,85,80,90),3624),
 'Payday Rohit pointing':((90,95,80,100,95,85,95),3617),
 'Rohit 0% GST':((85,95,100,100,90,80,95),3526),
 'Fear father-daughter':((80,40,0,80,75,80,85),3946),
 'Diwali diyas':((90,75,100,35,85,85,95),3654),
 'Payday Rohit family':((85,95,80,100,95,80,95),3480),
 '1/2/3 Cr desk man':((80,50,100,75,75,80,85),None),
 'Monsoon salaried':((85,60,100,30,75,80,90),4031),
 'Telugu launch actor':((90,90,100,90,90,75,90),None),
 'Onam pookalam':((80,65,0,45,75,75,90),3730),
}
dec={
 'Marathi_cloth_2':(70,55,0,10,65,75,80),'English_pricing_3':(90,55,0,10,70,85,80),'Malayalam_family_2':(70,55,0,80,55,70,80),
 'Kannada_2':(70,55,0,50,60,70,80),'English_bus_4':(65,55,0,45,35,70,80),'Tamil_ring_1':(55,55,0,10,50,65,80),
 'Kannada_bus':(60,55,0,30,35,65,80),'Hindi_family':(70,55,0,75,60,75,80),'English_stairs_2':(75,60,0,25,45,80,80),
 'Malayalam_calendar_2':(65,55,0,15,30,80,80),'English_domino_5':(75,60,0,20,45,80,80),'Hindi_bus':(65,55,0,30,35,70,80),
 'English_silhouette_1':(85,55,0,40,75,70,85),'Bengali_family':(55,55,0,55,60,60,80),'Hindi_calendar':(65,55,0,35,30,75,80),
 'Marathi_calendar_3':(60,55,0,50,30,65,80),'Tamil_calendar_2':(65,55,0,15,30,75,80),'Kannada_calendar_1':(65,55,0,15,30,75,80),
 'Telugu_calendar':(65,55,0,15,30,70,80),'Marathi_silhouette_1':(85,55,0,40,75,60,85),'Bengali_calendar':(50,55,0,15,25,55,80)}
K=list(W)
if __name__=='__main__':
  for n,(g,c) in win.items(): print(f'{tot(dict(zip(K,g))):3d}  {n}  {c}')
  print()
  live={'English_silhouette_1':3445,'Marathi_silhouette_1':4234,'Hindi_family':4737,'Hindi_calendar':5769,'Hindi_bus':8026,'Telugu_calendar':16426}
  for n,g in sorted(dec.items(),key=lambda x:-tot(dict(zip(K,x[1])))): print(f'{tot(dict(zip(K,g))):3d}  {n}  {live.get(n,"")}')
