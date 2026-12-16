from palmmicrostock import PalmmicroStock, IbkrStock

class GridTrading:
	CURR_FUT = '202703'
	NEXT_FUT = '202706'

	def __init__(self, bRunning):
		self.bRunning = bRunning
		self.arOrder = {}
		self.spx_cal = {}
		if self.bRunning:
			self.arOrder['KWEB'] = self._getOrderArray([18.65, 19.63, 20.69, 21.59, 21.71, 21.95, 22.50, 22.71, 24.31, 28.99, 30.40, 42.15], 200, 2, -1)
			self.arOrder['TLT'] = self._getOrderArray([77.01, 79.07, 80.93, 81.16, 82.00, 82.80, 83.47, 88.11], 100, 1, -1)
			self.arOrder['SPX'] = self._getOrderArray([5771.31, 6848.71, 6997.69, 7159.06, 7205.79, 7562.88, 8124.90, 8178.86])
			self._adjustOrderArray('MES' + self.CURR_FUT, self.arOrder['SPX'], 1.0093, -1, 2)
			self._adjustOrderArray('MES' + self.NEXT_FUT, self.arOrder['SPX'], 1.0194, -1, -1)
            
	@staticmethod
	def _getOrderArray(arPrice = [], iSize = 1, iBuyPos = -1, iSellPos = -1, iAvgPos = -1):
		iLen = len(arPrice)
		if iSellPos >= iLen or iSellPos < -1:
			iSellPos = -1
		if iBuyPos  >= iLen or iBuyPos < -1:
			iBuyPos = -1
		ar = {'price': arPrice,
			  'BUY_id': -1,
			  'SELL_id': -1,
			  'BUY_pos': iBuyPos,
			  'SELL_pos': iSellPos,
			  'BUY_org_pos': iBuyPos,
			  'SELL_org_pos': iSellPos,
			  'VWAP_pos': iAvgPos,
			  'size': iSize
			 }
		return ar

	@staticmethod
	def _adjustPriceArray(arPrice, fAdjust):
		arNew = []
		for fPrice in arPrice:
			arNew.append(round(round(4.0 * fPrice * fAdjust) / 4.0, 2))
		return arNew

	def _adjustOrderArray(self, strSymbol, arOrder, fAdjust, iBuyPos = -1, iSellPos = -1):
		self.arOrder[strSymbol] = self._getOrderArray(self._adjustPriceArray(arOrder['price'], fAdjust), arOrder['size'], iBuyPos, iSellPos)
		self.spx_cal[strSymbol] = Calibration(strSymbol)

	def GetSymbolArray(self):
		return self.arOrder.keys()

	def Run(self):
		if self.bRunning:
			for stock in IbkrStock.GetGridStock().values():
				for strType in stock.GetTypeList():
					if stock.IsUpdated(strType):
						(strSymbol, fPrice), = stock.GetNamePrice(strType).items()
						arOrder = self.arOrder[strSymbol]
						iSize = arOrder['size']
						arPrice = arOrder['price']
						if strType == 'BUY':
							self._bidPriceTrade(strSymbol, fPrice, arOrder, iSize, arPrice)
						else:
							self._askPriceTrade(strSymbol, fPrice, arOrder, iSize, arPrice)
						stock.SetUpdated(strType, False)
				if PalmmicroStock.IsMarketOpen():
					if stock.IsUpdated('LAST'):
						self._lastPriceTrade(stock)
						stock.SetUpdated('LAST', False)

	def _askPriceTrade(self, strSymbol, fSell, arOrder, iSize, arPrice):
		iPos = arOrder['BUY_org_pos']
		if iPos != -1:
			fPrice = arPrice[iPos]
			if arOrder['BUY_id'] == -1:
				if fSell > fPrice:
					arOrder['BUY_id'] = self._placeOrder(strSymbol, fPrice, iSize, 'BUY')
				elif iPos >= 1:
					iActPos = iPos - 1
					if fSell > arPrice[iActPos]:
						arOrder['BUY_id'] = self._placeOrder(strSymbol, arPrice[iActPos], iSize, 'BUY')
						arOrder['BUY_pos'] = iActPos
			elif iPos != arOrder['BUY_pos']:
				if fSell > fPrice:
					self._placeOrder(strSymbol, fPrice, iSize, 'BUY', arOrder['BUY_id'])
					arOrder['BUY_pos'] = iPos

	def _bidPriceTrade(self, strSymbol, fBuy, arOrder, iSize, arPrice):
		iPos = arOrder['SELL_org_pos']
		if iPos != -1:
			fPrice = arPrice[iPos]
			if arOrder['SELL_id'] == -1:
				if fBuy < fPrice:
					arOrder['SELL_id'] = self._placeOrder(strSymbol, fPrice, iSize, 'SELL')
				elif iPos < len(arPrice) - 1:
					iActPos = iPos + 1
					if fBuy < arPrice[iActPos]:
						arOrder['SELL_id'] = self._placeOrder(strSymbol, arPrice[iActPos], iSize, 'SELL')
						arOrder['SELL_pos'] = iActPos
			elif iPos != arOrder['SELL_pos']:
				if fBuy < fPrice:
					self._placeOrder(strSymbol, fPrice, iSize, 'SELL', arOrder['SELL_id'])
					arOrder['SELL_pos'] = iPos

	def __get_buy_symbol(self, strSymbol):
		if strSymbol.startswith('MES'):
			#return 'MES' + self.NEXT_FUT
			return 'MES' + self.CURR_FUT
		else:
			return strSymbol

	def __get_sell_symbol(self, strSymbol):
		if strSymbol.startswith('MES'):
			#return 'MES' + self.NEXT_FUT
			return 'MES' + self.CURR_FUT
		else:
			return strSymbol

	def _lastPriceTrade(self, stock):
		(strSymbol, fLast), = stock.GetNamePrice().items()
		if strSymbol.startswith('MES'):
			fAdjust = self.spx_cal[strSymbol].Calc(fLast)
			if fAdjust > 1.0:
				arOrder = self.arOrder[strSymbol]
				arNew = self._adjustPriceArray(self.arOrder['SPX']['price'], fAdjust)
				for iIndex in range(len(arNew)):
					fNew = arNew[iIndex]
					if abs(fNew - arOrder['price'][iIndex]) > 0.01:
						arOrder['price'][iIndex] = fNew
						if strSymbol == self.__get_buy_symbol(strSymbol):
							if arOrder['BUY_id'] != -1 and arOrder['BUY_pos'] == iIndex:
								self._placeOrder(strSymbol, fNew, arOrder['size'], 'BUY', arOrder['BUY_id'])
						if strSymbol == self.__get_sell_symbol(strSymbol):
							if arOrder['SELL_id'] != -1 and arOrder['SELL_pos'] == iIndex:
								self._placeOrder(strSymbol, fNew, arOrder['size'], 'SELL', arOrder['SELL_id'])
				print(arOrder)
		elif strSymbol == 'SPX':
			for key in self.spx_cal:
				self.spx_cal[key].SetPrice(fLast)

	def _placeOrder(self, strSymbol, fPrice, iSize, strAction, iOrderId = -1):
		print('Place', strAction, 'order', strSymbol)
		return IbkrStock.PlaceOrder(strSymbol, fPrice, iSize, strAction, iOrderId)


class Calibration:
	def __init__(self, strDisplay):
		self.strDisplay = strDisplay
		self.fPrice = None
		self.Reset()

	def Reset(self):
		self.fTotal = 0.0
		self.iCount = 0

	def SetPrice(self, fPrice):
		self.fPrice = fPrice

	def Calc(self, fPeerPrice):
		if self.fPrice is not None:
			fRatio = fPeerPrice / self.fPrice
			self.fTotal += fRatio
			self.iCount += 1
			if self.iCount > 100:
				fAvg = round(self.fTotal / self.iCount, 4)
				print(self.strDisplay, 'last', round(fRatio, 4), 'avg', fAvg)
				self.Reset()
				return fAvg
		return 0.0
